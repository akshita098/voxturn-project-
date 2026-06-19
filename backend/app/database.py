from __future__ import annotations

from pathlib import Path
from typing import Any
import sqlite3

from .config import DB_PATH


ORDER_COLUMNS = [
    "Customer_ID",
    "Customer_Name",
    "Email",
    "Phone",
    "Order_ID",
    "Order_Date",
    "Product_Name",
    "Quantity",
    "Order_Amount",
    "Status",
    "Tracking_Number",
    "Shipping_Address",
    "Estimated_Delivery",
    "Actual_Delivery",
]


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def initialize_database(db_path: Path = DB_PATH) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_orders (
                Customer_ID TEXT,
                Customer_Name TEXT,
                Email TEXT,
                Phone TEXT,
                Order_ID TEXT PRIMARY KEY,
                Order_Date TEXT,
                Product_Name TEXT,
                Quantity INTEGER,
                Order_Amount REAL,
                Status TEXT,
                Tracking_Number TEXT,
                Shipping_Address TEXT,
                Estimated_Delivery TEXT,
                Actual_Delivery TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                caller TEXT,
                message TEXT NOT NULL,
                intent TEXT NOT NULL,
                entities_json TEXT NOT NULL,
                response TEXT NOT NULL,
                mode TEXT DEFAULT 'rules',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        # Lightweight migration: add columns to pre-existing conversations tables.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(conversations)")}
        for column in ("mode", "session_id", "caller"):
            if column not in columns:
                default = " DEFAULT 'rules'" if column == "mode" else ""
                conn.execute(f"ALTER TABLE conversations ADD COLUMN {column} TEXT{default}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_session ON conversations(session_id)"
        )


def replace_orders(rows: list[dict[str, Any]], db_path: Path = DB_PATH) -> int:
    initialize_database(db_path)
    normalized_rows = [_normalize_row(row) for row in rows]
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM customer_orders")
        placeholders = ", ".join(["?"] * len(ORDER_COLUMNS))
        column_list = ", ".join(ORDER_COLUMNS)
        conn.executemany(
            f"INSERT INTO customer_orders ({column_list}) VALUES ({placeholders})",
            [[row.get(col) for col in ORDER_COLUMNS] for row in normalized_rows],
        )
    return len(normalized_rows)


def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    normalized = {column: row.get(column) for column in ORDER_COLUMNS}
    if normalized["Phone"] is not None:
        normalized["Phone"] = str(normalized["Phone"]).strip()
    if normalized["Order_ID"] is not None:
        normalized["Order_ID"] = str(normalized["Order_ID"]).strip().upper()
    return normalized
