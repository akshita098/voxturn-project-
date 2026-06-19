from __future__ import annotations

from typing import Any

from .database import get_connection, initialize_database


def dashboard_summary() -> dict[str, Any]:
    """Aggregate counts over the conversations log for the dashboard."""
    initialize_database()
    with get_connection() as conn:
        total = conn.execute("SELECT COUNT(*) AS n FROM conversations").fetchone()["n"]
        by_intent = [
            {"intent": row["intent"], "count": row["n"]}
            for row in conn.execute(
                "SELECT intent, COUNT(*) AS n FROM conversations GROUP BY intent ORDER BY n DESC"
            )
        ]
        by_mode = [
            {"mode": row["mode"], "count": row["n"]}
            for row in conn.execute(
                "SELECT mode, COUNT(*) AS n FROM conversations GROUP BY mode ORDER BY n DESC"
            )
        ]
        orders = conn.execute("SELECT COUNT(*) AS n FROM customer_orders").fetchone()["n"]

    return {
        "total_conversations": total,
        "total_orders": orders,
        "by_intent": by_intent,
        "by_mode": by_mode,
    }


def conversation_logs(limit: int = 50) -> list[dict[str, Any]]:
    """Most recent conversation rows for the call-log view."""
    initialize_database()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, session_id, caller, message, intent, response, mode, created_at "
            "FROM conversations ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
