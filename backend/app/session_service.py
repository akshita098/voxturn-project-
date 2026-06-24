from __future__ import annotations

import json
import re

from .database import get_connection, initialize_database

# Conversation memory is sourced from the persisted `conversations` table, keyed
# by session_id (the call UUID for telephony, or a per-tab id for the web chat).
# This makes multi-turn memory durable across backend restarts. We replay the
# last few turns as chat messages for the agent.
_MAX_TURNS = 6  # last N user+assistant exchanges

_ORD_PATTERN = re.compile(r"\bORD[-\s]?\d{3,}\b", re.IGNORECASE)


def get_history(session_id: str | None) -> list[dict[str, str]]:
    """Return prior turns for a session as [{role, content}, ...], oldest first."""
    if not session_id:
        return []
    initialize_database()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT message, response FROM conversations "
            "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, _MAX_TURNS),
        ).fetchall()

    messages: list[dict[str, str]] = []
    for row in reversed(rows):  # back to chronological order
        messages.append({"role": "user", "content": row["message"]})
        messages.append({"role": "assistant", "content": row["response"]})
    return messages


def get_last_order_id(session_id: str | None) -> str | None:
    """Return the most recent order ID mentioned in this session, if any.

    Scans stored entities_json and ORD tokens in prior user/assistant messages so
    follow-up questions like "what is the date of the order?" stay DB-grounded."""
    if not session_id:
        return None
    initialize_database()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT entities_json, message, response FROM conversations "
            "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, _MAX_TURNS),
        ).fetchall()

    for row in rows:
        try:
            entities = json.loads(row["entities_json"] or "{}")
        except (json.JSONDecodeError, TypeError):
            entities = {}
        oid = entities.get("order_id")
        if oid:
            return str(oid).strip().upper()
        for text in (row["message"], row["response"]):
            found = _order_id_from_text(text)
            if found:
                return found
    return None


def _order_id_from_text(text: str | None) -> str | None:
    if not text:
        return None
    match = _ORD_PATTERN.search(text)
    if not match:
        return None
    return re.sub(r"[-\s]", "", match.group(0)).upper()


def clear_session(session_id: str) -> None:
    if not session_id:
        return
    initialize_database()
    with get_connection() as conn:
        conn.execute("DELETE FROM conversations WHERE session_id = ?", (session_id,))
