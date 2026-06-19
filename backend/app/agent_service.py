from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import json
import re

import requests

from .config import (
    AGENT_MAX_STEPS,
    LLAMA_BASE_URL,
    LLAMA_MODEL,
    LLM_MAX_TOKENS,
    LLM_TEMPERATURE,
    LLM_TIMEOUT,
)
from .logger import get_logger
from .tools import TOOL_SCHEMAS, dispatch_tool

log = get_logger("backend")


class LLMUnavailable(RuntimeError):
    """Raised when the LLM endpoint can't be reached, so callers can fall back."""


def _render_tools() -> str:
    lines = []
    for schema in TOOL_SCHEMAS:
        fn = schema["function"]
        props = fn.get("parameters", {}).get("properties", {})
        params = ", ".join(props.keys()) or "none"
        lines.append(f"- {fn['name']}({params}): {fn['description']}")
    return "\n".join(lines)


# Gemma (and most small models on llama.cpp) don't support OpenAI native
# function-calling, so we drive tools through a plain-text JSON protocol that any
# model can follow.
SYSTEM_PROMPT = (
    "You are Voxturn, a friendly customer-support voice agent for an e-commerce "
    "order-tracking service. You help customers track orders, register complaints, "
    "request refunds, and reach a human agent.\n\n"
    "You have these tools:\n"
    f"{_render_tools()}\n\n"
    "PROTOCOL — follow it exactly:\n"
    "- When you need data or an action, reply with ONLY a JSON object on a single "
    'line: {"tool": "<name>", "arguments": {<args>}} and nothing else.\n'
    "- You will then receive a line starting with TOOL_RESULT containing the JSON "
    "result. Use it to answer.\n"
    "- When you are ready to answer the customer, reply with plain text and NO JSON.\n\n"
    "CRITICAL RULES:\n"
    "- NEVER invent order details, statuses, tracking numbers, or dates. The ONLY "
    "source of order data is the get_order_status / find_orders_by_phone tools. If a "
    "tool says not found, tell the customer it was not found.\n"
    "- If you don't have an order ID or phone number needed for a lookup, ask the "
    "customer for it (plain text) instead of guessing.\n"
    "- Reply in the SAME language the customer used (English, Hindi, Marathi, or "
    "Gujarati; romanized is fine). Keep replies short — they are spoken aloud.\n\n"
    'Example:\nCustomer: "Where is order ORD50001?"\n'
    'You: {"tool": "get_order_status", "arguments": {"order_id": "ORD50001"}}\n'
    'TOOL_RESULT: {"found": true, "status": "Shipped", "estimated_delivery": "2025-05-13"}\n'
    'You: Your order ORD50001 has shipped and should arrive by 2025-05-13.'
)


@dataclass
class AgentResult:
    response: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    steps: int = 0


def run_agent(
    message: str,
    history: list[dict[str, str]] | None = None,
    caller_phone: str | None = None,
    grounding: Any = None,
) -> AgentResult:
    """Run the prompt-based agentic tool loop for one user turn.

    `grounding` is verified order data (looked up deterministically before the
    agent runs) injected as the source of truth — this prevents a small model
    from hallucinating order statuses/dates when an ID or phone is known.
    Raises LLMUnavailable if the LLM endpoint cannot be reached.
    """
    # Gemma has no separate system role and requires strict user/assistant
    # alternation, so we keep a single system message and never emit two
    # same-role messages in a row.
    system = SYSTEM_PROMPT
    if caller_phone:
        system += (
            f"\n\nThe customer is calling from phone number {caller_phone}. "
            "Use it with find_orders_by_phone if they have no order ID."
        )
    if grounding:
        system += (
            "\n\nVERIFIED ORDER DATA (the ONLY source of truth for order details — "
            "do not state any status, date, or tracking number not present here):\n"
            f"{json.dumps(grounding, ensure_ascii=False)}\n"
            "Answer the customer's message directly from this data, in plain text "
            "(no JSON, no tool calls)."
        )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": message})

    # Fast path: when the order data is already grounded, the model has everything
    # it needs — do ONE call to phrase it (no slow tool loop). This is what makes a
    # telephony turn complete in a few seconds instead of 30-60s.
    if grounding:
        content = _chat_completion(messages)
        return AgentResult(response=_strip_json(content), tool_calls=[], steps=1)

    used_tools: list[dict[str, Any]] = []
    seen: set[str] = set()

    for step in range(1, AGENT_MAX_STEPS + 1):
        content = _chat_completion(messages)
        call = _extract_tool_call(content)

        if call is None:
            return AgentResult(response=content.strip(), tool_calls=used_tools, steps=step)

        name, arguments = call
        result = dispatch_tool(name, arguments)
        used_tools.append({"name": name, "arguments": arguments, "result": result})
        messages.append({"role": "assistant", "content": content})

        key = f"{name}:{json.dumps(arguments, sort_keys=True)}"
        repeated = key in seen
        seen.add(key)

        # Feed the result back with a directive to answer. If the model already
        # made this exact call, it's looping — force a final plain-text answer.
        directive = (
            "Now reply to the customer in their language using ONLY this data. "
            "Do NOT output JSON."
            if repeated
            else "Use this to reply, or call another tool if needed."
        )
        messages.append(
            {
                "role": "user",
                "content": f"TOOL_RESULT: {json.dumps(result, ensure_ascii=False)}\n{directive}",
            }
        )
        if repeated:
            final = _chat_completion(messages)
            return AgentResult(
                response=_strip_json(final), tool_calls=used_tools, steps=step
            )

    # Hit the step cap — messages already end with a user turn, so ask once more.
    final = _chat_completion(messages)
    return AgentResult(response=_strip_json(final), tool_calls=used_tools, steps=AGENT_MAX_STEPS)


def _strip_json(content: str) -> str:
    """If the model still returned a tool-call JSON instead of prose, drop it so
    the caller falls back to the rule-based reply rather than showing raw JSON."""
    stripped = content.strip()
    if _extract_tool_call(stripped) is not None:
        return ""
    return stripped


def _chat_completion(messages: list[dict[str, Any]]) -> str:
    payload = {
        "model": LLAMA_MODEL,
        "messages": messages,
        "temperature": LLM_TEMPERATURE,
        "max_tokens": LLM_MAX_TOKENS,
    }
    try:
        resp = requests.post(
            f"{LLAMA_BASE_URL}/chat/completions", json=payload, timeout=LLM_TIMEOUT
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise LLMUnavailable(str(exc)) from exc

    try:
        return resp.json()["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, ValueError) as exc:
        raise LLMUnavailable(f"Malformed LLM response: {exc}") from exc


def _extract_tool_call(content: str) -> tuple[str, dict[str, Any]] | None:
    """Find a {"tool": ..., "arguments": {...}} object in the model output."""
    if not content or '"tool"' not in content:
        return None
    # Strip code fences if the model wrapped the JSON.
    text = re.sub(r"```(?:json)?|```", "", content)
    # Scan for balanced JSON objects and pick the first one with a "tool" key.
    for match in _iter_json_objects(text):
        try:
            obj = json.loads(match)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "tool" in obj:
            args = obj.get("arguments")
            return str(obj["tool"]), args if isinstance(args, dict) else {}
    return None


def _iter_json_objects(text: str):
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start != -1:
                    yield text[start : i + 1]
