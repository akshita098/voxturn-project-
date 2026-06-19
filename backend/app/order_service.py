from __future__ import annotations

from typing import Any

from .database import get_connection, initialize_database


def get_order_by_order_id(order_id: str) -> dict[str, Any] | None:
    initialize_database()
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM customer_orders WHERE upper(Order_ID) = upper(?)",
            (order_id.strip(),),
        ).fetchone()
    return dict(row) if row else None


def get_orders_by_phone(phone: str) -> list[dict[str, Any]]:
    initialize_database()
    digits = "".join(ch for ch in phone if ch.isdigit())
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM customer_orders WHERE Phone = ? ORDER BY Order_Date DESC",
            (digits,),
        ).fetchall()
    return [dict(row) for row in rows]
