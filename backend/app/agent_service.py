from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator
import asyncio
import json
import re

import httpx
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
from .llm_service import generate_not_found_response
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
    "- NEVER state an order date, status, address, amount, or tracking number unless "
    "you received it from a TOOL_RESULT in this turn. Do NOT guess from conversation "
    "history alone.\n"
    "- If the customer asks about 'the order' but you have no tool result yet, call "
    "get_order_status with the order ID from the conversation, or ask for the order ID.\n"
    "- If you don't have an order ID or phone number needed for a lookup, ask the "
    "customer for it (plain text) instead of guessing.\n"
    "- Sound like a warm, professional human support agent on a phone call: be "
    "polite and conversational, acknowledge the customer, and use natural spoken "
    "language (no lists, symbols, or jargon).\n"
    "- Reply in the SAME language the customer used (English, Hindi, Marathi, or "
    "Gujarati; romanized is fine). Keep replies to one or two short spoken sentences.\n\n"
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


def _build_messages(
    message: str,
    history: list[dict[str, str]] | None,
    caller_phone: str | None,
    grounding: Any,
) -> list[dict[str, Any]]:
    """Assemble the chat messages for one turn (shared by blocking + streaming).

    Gemma has no separate system role and requires strict user/assistant
    alternation, so we keep a single system message and never emit two same-role
    messages in a row.
    """
    # Grounded path: the order is already resolved deterministically. Give the
    # small model a MINIMAL prompt (no tool protocol, which only confuses it) with
    # a compact fact line and a strict instruction, so it can't hallucinate the id,
    # status, or dates. Run at temperature 0 (see run_agent / arun_agent_stream).
    if grounding:
        system = (
            "You are Voxturn, a friendly e-commerce customer-support voice agent."
            + _grounding_instruction(grounding)
        )
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        messages.extend(history or [])
        messages.append({"role": "user", "content": message})
        return messages

    # Non-grounded path: the full tool-calling protocol (refunds, complaints, or
    # lookups that still need a tool).
    system = SYSTEM_PROMPT
    if caller_phone:
        system += (
            f"\n\nThe customer is calling from phone number {caller_phone}. "
            "Use it with find_orders_by_phone if they have no order ID."
        )
    messages = [{"role": "system", "content": system}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": message})
    return messages


# Human-readable labels for every CSV/DB column, in a sensible spoken order. We
# pass the WHOLE record to the model (the only source of truth) so it can answer
# any question — amount, address, quantity, dates — without inventing anything.
_ORDER_FIELD_LABELS = [
    ("Order_ID", "order id"),
    ("Customer_Name", "customer name"),
    ("Email", "email"),
    ("Phone", "phone"),
    ("Order_Date", "order date"),
    ("Product_Name", "product"),
    ("Quantity", "quantity"),
    ("Order_Amount", "order amount"),
    ("Status", "status"),
    ("Tracking_Number", "tracking number"),
    ("Shipping_Address", "shipping address"),
    ("Estimated_Delivery", "estimated delivery"),
    ("Actual_Delivery", "actual delivery"),
]


def _order_fact(order: dict[str, Any]) -> str:
    """Full record of one order for the grounded prompt (money in Indian Rupees)."""
    parts = []
    for key, label in _ORDER_FIELD_LABELS:
        val = order.get(key)
        if val in (None, ""):
            continue
        if key == "Order_Amount":
            val = f"{val} Indian Rupees"
        parts.append(f"{label}: {val}")
    # Include any extra columns not in the label list, so nothing is hidden.
    for key, val in order.items():
        if key not in dict(_ORDER_FIELD_LABELS) and val not in (None, "", False):
            parts.append(f"{key}: {val}")
    return "; ".join(parts) + "."


def _grounding_instruction(grounding: Any) -> str:
    """Build the strict grounded instruction for the (already-resolved) order(s).

    Speech-to-text often mishears the spoken digits, so we tell the model the
    record IS the customer's order and to trust it rather than the spoken number —
    and to state the canonical Order_ID and status exactly as given."""
    # No order matched what the customer said.
    if isinstance(grounding, dict) and grounding.get("found") is False:
        spoken = grounding.get("order_id", "that order")
        return (
            f"\n\nNo order matches what the customer said ({spoken}). Warmly apologise that "
            "you couldn't find that order and gently ask them to double-check and repeat the "
            "order ID. Do NOT invent any order details. Reply in one natural spoken sentence."
        )
    # Phone lookup returned one or more orders.
    if isinstance(grounding, dict) and "orders" in grounding:
        facts = " ".join(_order_fact(o) for o in grounding["orders"][:5])
        return (
            "\n\nThe customer is asking about their order(s). Speech-to-text may mishear "
            "digits, but these records ARE their orders — trust them.\n" + facts + "\n"
            "Reply with ONE short, friendly spoken sentence. Use the Order_IDs and statuses "
            "exactly as in the records. For dates use only Order_Date, Estimated_Delivery, "
            "or Actual_Delivery from the records. If a field is missing, say you do not "
            "have it. Do not invent anything."
        )
    # Single resolved order. Give the model the FULL record as the only source of
    # truth so it can answer any question (amount, address, quantity, dates) without
    # hallucinating. Keep the canonical Order_ID it must echo (the spoken number may
    # be misheard) and force Indian Rupees for money. Runs at temperature 0.
    o = grounding
    oid = o.get("Order_ID")
    return (
        "\n\nThe customer's full order record below is the ONLY source of truth — "
        "answer strictly from it and never invent, guess, or change any value. "
        "All money amounts are in Indian Rupees (say \"rupees\"; never use dollars "
        "or the $ sign):\n" + _order_fact(o) + "\n"
        f"The number the customer said may be misheard, so you MUST refer to the order "
        f"as '{oid}' and no other order number. State the status exactly as written. "
        "For dates use ONLY order date, estimated delivery, or actual delivery values "
        "from the record — never invent a date. If the customer asks for a field that "
        "is missing from the record, say you do not have it. "
        "Answer the customer's question using only these facts, in one warm, natural "
        "spoken sentence, like a friendly human support agent."
    )


def _is_order_not_found_grounding(grounding: Any) -> bool:
    return isinstance(grounding, dict) and grounding.get("found") is False


def _is_order_data_question(message: str) -> bool:
    """True when the user is asking for order facts that require a DB lookup."""
    lower = message.lower()
    markers = (
        "order",
        "status",
        "date",
        "address",
        "tracking",
        "delivered",
        "transit",
        "shipped",
        "delivery",
        "amount",
        "when",
        "package",
    )
    return any(marker in lower for marker in markers)


def _allowed_grounded_dates(grounding: dict[str, Any]) -> set[str]:
    return {
        str(grounding[field]).strip()
        for field in ("Order_Date", "Estimated_Delivery", "Actual_Delivery")
        if grounding.get(field)
    }


def _repair_grounded_response(
    content: str, grounding: Any, message: str
) -> str:
    """Replace invented dates/status in a grounded reply with DB facts."""
    if not isinstance(grounding, dict) or not grounding.get("Order_ID"):
        return content

    oid = str(grounding["Order_ID"])
    allowed_dates = _allowed_grounded_dates(grounding)
    stated_dates = re.findall(r"\d{4}-\d{2}-\d{2}", content)
    invented_date = any(d not in allowed_dates for d in stated_dates)

    db_status = str(grounding.get("Status") or "")
    status_mismatch = bool(
        db_status
        and _looks_like_invented_order_status(content)
        and db_status.lower() not in content.lower()
    )

    if not invented_date and not status_mismatch:
        return content

    lower = message.lower()
    if "date" in lower and grounding.get("Order_Date"):
        return f"The order date for {oid} is {grounding['Order_Date']}."
    if any(w in lower for w in ("address", "shipping", "deliver to")) and grounding.get(
        "Shipping_Address"
    ):
        return f"The shipping address for {oid} is {grounding['Shipping_Address']}."
    if any(w in lower for w in ("status", "transit", "delivered", "shipped")) and grounding.get(
        "Status"
    ):
        return f"The status of {oid} is {grounding['Status']}."
    if invented_date and grounding.get("Order_Date"):
        return f"The order date for {oid} is {grounding['Order_Date']}."
    if status_mismatch and grounding.get("Status"):
        return f"The status of {oid} is {grounding['Status']}."
    return content


def run_agent(
    message: str,
    history: list[dict[str, str]] | None = None,
    caller_phone: str | None = None,
    grounding: Any = None,
    language: str = "en",
) -> AgentResult:
    """Run the prompt-based agentic tool loop for one user turn.

    `grounding` is verified order data (looked up deterministically before the
    agent runs) injected as the source of truth — this prevents a small model
    from hallucinating order statuses/dates when an ID or phone is known.
    Raises LLMUnavailable if the LLM endpoint cannot be reached.
    """
    if _is_order_not_found_grounding(grounding):
        return AgentResult(
            response=generate_order_not_found(
                message, history, language, grounding.get("order_id")
            ),
            tool_calls=[],
            steps=1,
        )

    messages = _build_messages(message, history, caller_phone, grounding)

    # Fast path: when the order data is already grounded, the model has everything
    # it needs — do ONE call to phrase it (no slow tool loop). This is what makes a
    # telephony turn complete in a few seconds instead of 30-60s.
    if grounding:
        # Temperature 0: factual order data must be stated deterministically.
        content = _strip_json(_chat_completion(messages, temperature=0.0))
        content = _enforce_order_id(content, _grounded_order_id(grounding))
        content = _repair_grounded_response(content, grounding, message)
        return AgentResult(response=content, tool_calls=[], steps=1)

    used_tools: list[dict[str, Any]] = []
    seen: set[str] = set()

    for step in range(1, AGENT_MAX_STEPS + 1):
        content = _chat_completion(messages)
        call = _extract_tool_call(content)

        if call is None:
            if _is_order_data_question(message):
                return AgentResult(
                    response=generate_order_id_request(message, history, language),
                    tool_calls=used_tools,
                    steps=step,
                )
            return AgentResult(response=content.strip(), tool_calls=used_tools, steps=step)

        name, arguments = call
        result = dispatch_tool(name, arguments)
        if (
            name == "get_order_status"
            and isinstance(result, dict)
            and result.get("found") is False
        ):
            order_id = str(arguments.get("order_id") or "")
            return AgentResult(
                response=generate_order_not_found(
                    message, history, language, order_id or None
                ),
                tool_calls=used_tools,
                steps=step,
            )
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


def _enforce_order_id(text: str, canonical_id: str | None) -> str:
    """Guarantee the reply states the correct DB order id.

    A small model may echo the (possibly STT-misheard) number the customer said
    instead of the resolved order id. Since we already know the canonical Order_ID
    from the database, rewrite any order-number token in the reply to it, and make
    sure it appears at least once — so the customer never sees a wrong order id."""
    if not canonical_id:
        return text
    fixed = re.sub(r"ORD[\s-]?\d{3,}", canonical_id, text, flags=re.IGNORECASE)
    if fixed.strip() and canonical_id.lower() not in fixed.lower():
        fixed = f"{canonical_id}: {fixed.strip()}"
    return fixed


def _grounded_order_id(grounding: Any) -> str | None:
    """The canonical Order_ID for a single-order grounding (else None)."""
    if isinstance(grounding, dict) and grounding.get("Order_ID") and "orders" not in grounding:
        return str(grounding["Order_ID"])
    return None


def _strip_json(content: str) -> str:
    """If the model still returned a tool-call JSON instead of prose, drop it so
    the caller falls back to the rule-based reply rather than showing raw JSON."""
    stripped = content.strip()
    if _extract_tool_call(stripped) is not None:
        return ""
    return stripped


def _chat_completion(messages: list[dict[str, Any]], temperature: float | None = None) -> str:
    payload = {
        "model": LLAMA_MODEL,
        "messages": messages,
        "temperature": LLM_TEMPERATURE if temperature is None else temperature,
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


def generate_order_not_found(
    message: str,
    history: list[dict[str, str]] | None,
    language: str,
    order_id: str | None,
) -> str:
    """Agentically phrase an order-not-found reply without inventing order data.

    Uses a tightly constrained LLM call (like generate_order_id_request). Falls
    back to a deterministic template if the model hallucinates status details."""
    oid = (order_id or "").strip().upper()
    spoken = oid or "that order ID"
    fallback = generate_not_found_response(language, oid or None)
    system = (
        "You are Voxturn, a warm, professional phone support agent for e-commerce "
        "order tracking. The customer gave order ID "
        f"{spoken}, but it is NOT in the system — there is NO matching order. "
        "Do NOT state, guess, or invent any order status, product, tracking number, "
        "or delivery date. In ONE short, friendly spoken sentence, apologise that "
        "you could not process that order ID and ask them to double-check and repeat "
        "the correct order ID (the letters O R D followed by five digits). "
        f"Use the conversation so far for context. Reply in the customer's language "
        f"({language}; romanized is fine). No lists or symbols."
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": message})
    try:
        content = _chat_completion(messages, temperature=0.0).strip()
    except LLMUnavailable:
        return fallback
    if not content or _looks_like_invented_order_status(content):
        return fallback
    return content


def _looks_like_invented_order_status(text: str) -> bool:
    """True when the model invented shipment/status facts instead of saying not found."""
    lower = text.lower()
    status_markers = (
        "shipped",
        "processing",
        "processed",
        "delivered",
        "delivery",
        "tracking",
        "dispatch",
        "transit",
        "arrive",
        "expected to ship",
        "on the way",
        "out for delivery",
    )
    return any(marker in lower for marker in status_markers)


def generate_order_id_request(
    message: str,
    history: list[dict[str, str]] | None,
    language: str,
) -> str:
    """Dynamically ask the customer for their Order ID (no order is known yet).

    LLM-generated for natural, contextual wording — but tightly constrained so the
    small model cannot invent an order/status/tracking when it has no data."""
    system = (
        "You are Voxturn, a warm, professional phone support agent for e-commerce "
        "order tracking. You do NOT have the customer's order ID yet and you have NO "
        "order information. Do NOT state, guess, or invent any order, product, status, "
        "date, or tracking number. In ONE short, friendly spoken sentence, ask the "
        "customer for their order ID (it is the letters O R D followed by five digits). "
        f"Use the conversation so far for context. Reply in the customer's language "
        f"({language}; romanized is fine). No lists or symbols."
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": message})
    return _chat_completion(messages, temperature=0.3).strip()


def generate_reengage(
    history: list[dict[str, str]] | None,
    caller_phone: str | None,
    language: str,
) -> str:
    """Generate a short, contextual re-engage line when the caller goes silent.

    Uses replayed conversation history so the line fits where the call is (e.g.
    "Are you still there? I still need your order ID."). No static text. Raises
    LLMUnavailable if the LLM can't be reached so the caller can fall back."""
    system = (
        "You are Voxturn, a warm, professional phone support agent for e-commerce "
        "order tracking. The customer has gone quiet and said nothing. In ONE short, "
        "natural spoken sentence, gently check whether they're still there and nudge "
        "the conversation forward (e.g. ask again for what you still need, based on "
        "the conversation so far). Do NOT state or invent any order details. Reply in "
        f"the customer's language ({language}; romanized is fine). No lists or symbols."
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": "(The customer did not say anything.)"})
    return _chat_completion(messages, temperature=0.3).strip()


async def _achat_completion_stream(
    messages: list[dict[str, Any]], temperature: float | None = None
) -> AsyncIterator[str]:
    """Stream answer tokens from llama.cpp via SSE (httpx, async + cancellable).

    Yields content deltas as they arrive. Raises LLMUnavailable on any transport
    error so callers can speak the apology instead.
    """
    payload = {
        "model": LLAMA_MODEL,
        "messages": messages,
        "temperature": LLM_TEMPERATURE if temperature is None else temperature,
        "max_tokens": LLM_MAX_TOKENS,
        "stream": True,
    }
    url = f"{LLAMA_BASE_URL}/chat/completions"
    try:
        async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
            async with client.stream("POST", url, json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[len("data:") :].strip()
                    if data == "[DONE]":
                        break
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    try:
                        delta = obj["choices"][0].get("delta", {}).get("content")
                    except (KeyError, IndexError):
                        continue
                    if delta:
                        yield delta
    except httpx.HTTPError as exc:
        raise LLMUnavailable(str(exc)) from exc


async def arun_agent_stream(
    message: str,
    history: list[dict[str, str]] | None = None,
    caller_phone: str | None = None,
    grounding: Any = None,
    language: str = "en",
) -> AsyncIterator[str]:
    """Async token stream for one turn.

    When order data is `grounding`ed (the common order-tracking case) the model
    needs no tools, so we stream the single answer call token-by-token — this is
    what lets TTS start before the full reply is generated. For the non-grounded
    tool-loop path (refunds, complaints, lookups needing a tool), we defer to the
    blocking `run_agent` (which parses tool-call JSON) and yield its final answer
    in one piece. Raises LLMUnavailable if the LLM can't be reached.
    """
    if _is_order_not_found_grounding(grounding):
        yield generate_order_not_found(
            message, history, language, grounding.get("order_id")
        )
        return

    if grounding:
        messages = _build_messages(message, history, caller_phone, grounding)
        oid = _grounded_order_id(grounding)
        # Temperature 0: factual order data must be stated deterministically.
        if oid:
            # Buffer the short grounded reply so we can rewrite any misheard order
            # number to the canonical Order_ID before speaking it (correctness over
            # token-streaming — it's one short sentence).
            full = ""
            async for token in _achat_completion_stream(messages, temperature=0.0):
                full += token
            full = _enforce_order_id(full.strip(), oid)
            yield _repair_grounded_response(full, grounding, message)
        else:
            async for token in _achat_completion_stream(messages, temperature=0.0):
                yield token
        return

    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        None, lambda: run_agent(message, history, caller_phone, None, language)
    )
    if result.response:
        yield result.response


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
