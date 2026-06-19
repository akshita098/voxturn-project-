from __future__ import annotations

from typing import Any
import json
import re

from .agent_service import LLMUnavailable, run_agent
from .config import AGENT_ENABLED
from .database import get_connection, initialize_database
from .intent_service import detect_intent
from .llm_service import (
    generate_missing_entity_response,
    generate_not_found_response,
    generate_order_response,
    generate_simple_response,
)
from .logger import get_logger
from .order_service import get_order_by_order_id, get_orders_by_phone
from .session_service import get_history

log = get_logger("backend")


def handle_chat(
    message: str,
    session_id: str | None = None,
    caller_phone: str | None = None,
) -> dict[str, Any]:
    """Handle one user turn.

    Primary path is the agentic tool-calling loop; if the LLM is unreachable (or
    returns nothing), it falls back to the deterministic rule-based pipeline so
    the service always responds. `session_id` enables multi-turn memory and
    `caller_phone` (telephony caller ID) lets the agent look up orders directly.
    """
    intent_result = detect_intent(message)  # language + rule-based fallback data
    language = intent_result.language

    if AGENT_ENABLED:
        agent_payload = _try_agent(message, intent_result, session_id, caller_phone, language)
        if agent_payload is not None:
            return agent_payload

    return _rule_based_chat(message, intent_result, language, session_id, caller_phone)


def _try_agent(
    message: str,
    intent_result: Any,
    session_id: str | None,
    caller_phone: str | None,
    language: str,
) -> dict[str, Any] | None:
    try:
        # History is replayed from the persisted conversations table (DB-backed,
        # keyed by session_id), so memory survives restarts.
        result = run_agent(
            message,
            history=get_history(session_id),
            caller_phone=caller_phone,
            grounding=_grounding_for(intent_result.entities, caller_phone),
        )
    except LLMUnavailable as exc:
        log.warning("Agent LLM unavailable, falling back to rules: %s", exc)
        return None

    if _is_low_quality(result.response):
        log.warning("Agent returned empty/degenerate response, falling back to rules.")
        return None

    return _final_response(
        message,
        intent=intent_result.intent,
        language=language,
        entities=intent_result.entities,
        response=result.response,
        order=None,
        mode="agent",
        session_id=session_id,
        caller=caller_phone,
        tool_calls=result.tool_calls,
    )


def _grounding_for(
    entities: dict[str, str | None], caller_phone: str | None
) -> dict[str, Any] | None:
    """Deterministically fetch real order data when an ID or phone is known, so
    the agent is grounded and cannot hallucinate order details."""
    order_id = entities.get("order_id")
    if order_id:
        order = get_order_by_order_id(order_id)
        return order or {"order_id": order_id, "found": False}
    phone = entities.get("phone") or caller_phone
    if phone:
        orders = get_orders_by_phone(phone)
        if orders:
            return {"orders": orders}
    return None


def _is_low_quality(text: str) -> bool:
    """Reject empty or degenerate small-model output (e.g. runs of '****' or
    punctuation spam) so we fall back to the grounded rule-based reply."""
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


def _rule_based_chat(
    message: str,
    intent_result: Any,
    language: str,
    session_id: str | None = None,
    caller: str | None = None,
) -> dict[str, Any]:
    intent = intent_result.intent
    entities = intent_result.entities
    order: dict[str, Any] | None = None

    if intent == "order_tracking":
        order_id = entities.get("order_id")
        # Fall back to the telephony caller-id number when no phone was spoken.
        phone = entities.get("phone") or caller

        if order_id:
            order = get_order_by_order_id(order_id)
        elif phone:
            orders = get_orders_by_phone(phone)
            order = orders[0] if orders else None
        else:
            response = generate_missing_entity_response(language)
            return _final_response(
                message, intent, language, entities, response, None,
                mode="rules", session_id=session_id, caller=caller,
            )

        response = (
            generate_order_response(message, order, language)
            if order
            else generate_not_found_response(language)
        )
        return _final_response(
            message, intent, language, entities, response, order,
            mode="rules", session_id=session_id, caller=caller,
        )

    response = generate_simple_response(intent, language)
    return _final_response(
        message, intent, language, entities, response, None,
        mode="rules", session_id=session_id, caller=caller,
    )


def _final_response(
    message: str,
    intent: str,
    language: str,
    entities: dict[str, str | None],
    response: str,
    order: dict[str, Any] | None,
    mode: str = "rules",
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
