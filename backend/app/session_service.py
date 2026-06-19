from __future__ import annotations

from .database import get_connection, initialize_database

# Conversation memory is sourced from the persisted `conversations` table, keyed
# by session_id (the call UUID for telephony, or a per-tab id for the web chat).
# This makes multi-turn memory durable across backend restarts. We replay the
# last few turns as chat messages for the agent.
_MAX_TURNS = 6  # last N user+assistant exchanges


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


def clear_session(session_id: str) -> None:
    if not session_id:
        return
    initialize_database()
    with get_connection() as conn:
        conn.execute("DELETE FROM conversations WHERE session_id = ?", (session_id,))
