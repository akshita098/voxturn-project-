from __future__ import annotations

from typing import Any, AsyncIterator
import json
import re

from .agent_service import (
    LLMUnavailable,
    _extract_tool_call,
    arun_agent_stream,
    generate_order_id_request,
    generate_reengage,
    run_agent,
)
from .config import AGENT_ENABLED
from .database import get_connection, initialize_database
from .intent_service import detect_intent, resolve_order_id
from .logger import get_logger
from .order_service import get_order_by_order_id, get_orders_by_phone
from .session_service import get_history, get_last_order_id
from .text_chunking import SentenceChunker, chunk_text

log = get_logger("backend")

# Responses come ONLY from the LLM agent (no rule-based fallback). When the agent
# can't produce a usable reply (LLM unreachable, empty/degenerate output, or a
# tool-call leak), we speak this short apology in the caller's language instead of
# leaving them with silence.
_FALLBACK_MESSAGES = {
    "en": "Sorry, I can't process that right now. Please try again in a moment.",
    "hi": "Maaf kijiye, main abhi ise process nahi kar pa raha hoon. Kripya thodi der baad dobara koshish karein.",
    "mr": "Maaf kara, mala he ata handle karta yet nahi. Krupaya thodyaa velane punha prayatna kara.",
    "gu": "Maaf karsho, hu atyare aa process kari shakto nathi. Krupa kari thodi var pachhi farithi prayatna karo.",
}


def _fallback_message(language: str | None) -> str:
    return _FALLBACK_MESSAGES.get((language or "en"), _FALLBACK_MESSAGES["en"])


def _needs_order_id(
    intent_result: Any, caller_phone: str | None, session_id: str | None = None
) -> bool:
    """Order-tracking intent but no way to look the order up yet (no spoken Order ID
    and no order under the caller's phone). The agent should ASK for it — and must
    not invent order data — so we route to the constrained Order-ID request."""
    if intent_result.intent != "order_tracking":
        return False
    if intent_result.entities.get("order_id") or get_last_order_id(session_id):
        return False
    phone = intent_result.entities.get("phone") or caller_phone
    if phone and get_orders_by_phone(phone):
        return False
    return True


def handle_chat(
    message: str,
    session_id: str | None = None,
    caller_phone: str | None = None,
) -> dict[str, Any]:
    """Handle one user turn.

    Responses come only from the agentic tool-calling loop. `detect_intent` is
    used solely for language detection + entity extraction (which grounds the
    agent), not for generating replies. If the agent can't produce a usable reply
    (LLM unreachable / empty / degenerate), we return a short localized apology.
    `session_id` enables multi-turn memory and `caller_phone` (telephony caller
    ID) lets the agent look up orders directly.
    """
    intent_result = detect_intent(message)  # language + grounding entities only
    language = intent_result.language

    if AGENT_ENABLED:
        # The agent handles everything dynamically — including asking for a missing
        # Order ID — using replayed conversation history for context.
        agent_payload = _try_agent(message, intent_result, session_id, caller_phone, language)
        if agent_payload is not None:
            return agent_payload

    # Agent unavailable or unusable output — no rule fallback, speak the apology.
    return _final_response(
        message,
        intent=intent_result.intent,
        language=language,
        entities=intent_result.entities,
        response=_fallback_message(language),
        order=None,
        mode="agent_error",
        session_id=session_id,
        caller=caller_phone,
    )


def _try_agent(
    message: str,
    intent_result: Any,
    session_id: str | None,
    caller_phone: str | None,
    language: str,
) -> dict[str, Any] | None:
    # History is replayed from the persisted conversations table (DB-backed, keyed
    # by session_id), so memory survives restarts and gives the LLM context.
    history = get_history(session_id)
    try:
        if _needs_order_id(intent_result, caller_phone, session_id):
            # No order to look up yet — dynamically (and safely) ask for the ID.
            response = generate_order_id_request(message, history, language)
        else:
            result = run_agent(
                message,
                history=history,
                caller_phone=caller_phone,
                grounding=_grounding_for(
                    intent_result.entities, caller_phone, session_id
                ),
                language=language,
            )
            response = result.response
    except LLMUnavailable as exc:
        log.warning("Agent LLM unavailable, returning apology: %s", exc)
        return None

    if _is_low_quality(response):
        log.warning("Agent returned empty/degenerate response, returning apology.")
        return None

    return _final_response(
        message,
        intent=intent_result.intent,
        language=language,
        entities=intent_result.entities,
        response=response,
        order=None,
        mode="agent",
        session_id=session_id,
        caller=caller_phone,
    )


def _grounding_for(
    entities: dict[str, str | None],
    caller_phone: str | None,
    session_id: str | None = None,
) -> dict[str, Any] | None:
    """Deterministically fetch real order data when an ID or phone is known, so
    the agent is grounded and cannot hallucinate order details.

    Resolves the order ID from the current turn, then from session history, so
    follow-ups like "what is the date of the order?" stay tied to the same record."""
    order_id = entities.get("order_id") or get_last_order_id(session_id)
    if order_id:
        resolved = resolve_order_id(order_id)
        order = get_order_by_order_id(resolved)
        if order:
            return order
        return {"order_id": resolved, "found": False}
    phone = entities.get("phone") or caller_phone
    if phone:
        orders = get_orders_by_phone(phone)
        if orders:
            return {"orders": orders}
    return None


def _is_low_quality(text: str) -> bool:
    """Reject empty or degenerate small-model output (e.g. runs of '****' or
    punctuation spam) so we return the apology instead of speaking garbage."""
    stripped = text.strip()
    if len(stripped) < 2:
        return True
    letters = sum(ch.isalpha() for ch in stripped)
    if letters / len(stripped) < 0.4:  # mostly non-letters
        return True
    # A single character repeated many times in a row.
    if re.search(r"(.)\1{9,}", stripped):
        return True
    return False


def _looks_like_tool_call(text: str) -> bool:
    """True if the text is (or is becoming) a tool-call JSON / TOOL_RESULT leak
    rather than a spoken reply, so we never synthesize it."""
    return '"tool"' in text or "TOOL_RESULT" in text or _extract_tool_call(text) is not None


def _usable_reply(text: str) -> bool:
    """A reply is speakable only if it's neither degenerate nor a tool-call leak."""
    return not _is_low_quality(text) and not _looks_like_tool_call(text)


def _final_response(
    message: str,
    intent: str,
    language: str,
    entities: dict[str, str | None],
    response: str,
    order: dict[str, Any] | None,
    mode: str = "agent",
    session_id: str | None = None,
    caller: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    payload = {
        "message": message,
        "intent": intent,
        "language": language,
        "entities": entities,
        "order": order,
        "response": response,
        "mode": mode,
        "session_id": session_id,
        "tool_calls": tool_calls or [],
    }
    _store_conversation(message, intent, entities, response, mode, session_id, caller)
    return payload


def _store_conversation(
    message: str,
    intent: str,
    entities: dict[str, str | None],
    response: str,
    mode: str,
    session_id: str | None,
    caller: str | None,
) -> None:
    initialize_database()
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO conversations "
            "(session_id, caller, message, intent, entities_json, response, mode) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session_id, caller, message, intent, json.dumps(entities), response, mode),
        )


def handle_no_speech(
    session_id: str | None, caller_phone: str | None, language: str = "en"
) -> dict[str, Any]:
    """The caller said nothing this turn. Generate a short, contextual re-engage
    line with the LLM (using conversation history) instead of dead air or a canned
    prompt. Falls back to the apology only if the LLM is unreachable."""
    try:
        response = generate_reengage(get_history(session_id), caller_phone, language)
        mode = "agent"
        if _is_low_quality(response):
            response, mode = _fallback_message(language), "agent_error"
    except LLMUnavailable as exc:
        log.warning("Re-engage LLM unavailable, using apology: %s", exc)
        response, mode = _fallback_message(language), "agent_error"
    return _final_response(
        "", "order_tracking", language, {"order_id": None, "phone": None},
        response, None, mode=mode, session_id=session_id, caller=caller_phone,
    )


async def handle_chat_stream(
    message: str,
    session_id: str | None = None,
    caller_phone: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Streaming variant of handle_chat for the real-time WebSocket path (Phase 4).

    Yields events: {"type":"meta",...} once, then {"type":"chunk","text":...}
    per speakable sentence as the reply is produced, then {"type":"done",...}.
    Agent-only — same intent detection (for language + grounding), agent path, and
    persistence via the SAME _store_conversation so analytics/history match the
    HTTP path.

    The agent path streams tokens but holds the first chunk until enough text has
    accumulated to pass the _usable_reply gate (buffer-first-sentence): if the
    model is unavailable, degenerate, or leaks a tool call, nothing is spoken and
    we speak the short localized apology instead (no rule-based reply).
    """
    intent_result = detect_intent(message)
    intent = intent_result.intent
    language = intent_result.language
    entities = intent_result.entities

    yield {"type": "meta", "intent": intent, "language": language}

    if AGENT_ENABLED:
        history = get_history(session_id)

        # No order to look up yet — dynamically (and safely) ask for the Order ID
        # instead of letting the model invent order details.
        if _needs_order_id(intent_result, caller_phone, session_id):
            try:
                response = generate_order_id_request(message, history, language)
            except LLMUnavailable:
                response = ""
            if not _is_low_quality(response):
                _store_conversation(message, intent, entities, response, "agent", session_id, caller_phone)
                for chunk in chunk_text(response):
                    yield {"type": "chunk", "text": chunk}
                yield {"type": "done", "mode": "agent", "response": response,
                       "intent": intent, "language": language}
                return
            # else fall through to the apology below
            response = _fallback_message(language)
            _store_conversation(message, intent, entities, response, "agent_error", session_id, caller_phone)
            for chunk in chunk_text(response):
                yield {"type": "chunk", "text": chunk}
            yield {"type": "done", "mode": "agent_error", "response": response,
                   "intent": intent, "language": language}
            return

        grounding = _grounding_for(entities, caller_phone, session_id)
        chunker = SentenceChunker()
        buffered: list[str] = []
        gate_passed = False
        full = ""
        try:
            async for token in arun_agent_stream(
                message, history, caller_phone, grounding, language=language
            ):
                full += token
                # The small model sometimes emits raw tool-call JSON instead of
                # prose even on the grounded path; never speak that — abandon the
                # agent and fall back to the grounded rule-based reply (this is the
                # streaming equivalent of run_agent's _strip_json guard).
                if _looks_like_tool_call(full):
                    gate_passed = False
                    break
                for chunk in chunker.add(token):
                    if gate_passed:
                        yield {"type": "chunk", "text": chunk}
                    else:
                        buffered.append(chunk)
                        if _usable_reply(" ".join(buffered)):
                            gate_passed = True
                            for held in buffered:
                                yield {"type": "chunk", "text": held}
                            buffered = []
            else:
                # Generator finished (no break): flush and judge any held text.
                for chunk in chunker.flush():
                    if gate_passed:
                        yield {"type": "chunk", "text": chunk}
                    else:
                        buffered.append(chunk)
                if not gate_passed and buffered and _usable_reply(full):
                    gate_passed = True
                    for held in buffered:
                        yield {"type": "chunk", "text": held}
        except LLMUnavailable as exc:
            log.warning("Agent LLM unavailable (stream), speaking apology: %s", exc)
            gate_passed = False

        if gate_passed:
            response = full.strip()
            _store_conversation(message, intent, entities, response, "agent", session_id, caller_phone)
            yield {"type": "done", "mode": "agent", "response": response,
                   "intent": intent, "language": language}
            return
        log.warning("Agent stream did not yield a usable reply; speaking apology.")

    # No rule fallback — speak the short localized apology (chunked for TTS).
    response = _fallback_message(language)
    _store_conversation(message, intent, entities, response, "agent_error", session_id, caller_phone)
    for chunk in chunk_text(response):
        yield {"type": "chunk", "text": chunk}
    yield {"type": "done", "mode": "agent_error", "response": response,
           "intent": intent, "language": language}
