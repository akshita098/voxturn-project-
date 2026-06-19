from __future__ import annotations

from pathlib import Path
import argparse

from .config import EXCEL_DATA_PATH
from .database import get_connection, initialize_database
from .import_orders import import_orders
from .logger import get_logger

log = get_logger("backend")


def seed_orders(excel_path: str | Path | None = None) -> int:
    """Seed the SQLite `customer_orders` table from an Excel file.

    Reuses the existing Excel reader + `replace_orders` (full replace). The path
    defaults to EXCEL_DATA_PATH from the environment/config.
    """
    path = Path(excel_path) if excel_path else EXCEL_DATA_PATH
    if not path.exists():
        raise FileNotFoundError(
            f"Excel data file not found: {path}. Set EXCEL_DATA_PATH in .env."
        )
    count = import_orders(path)
    log.info("Seeded %s order rows from %s", count, path)
    return count


def order_count() -> int:
    initialize_database()
    with get_connection() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM customer_orders").fetchone()["n"]


def seed_if_empty(excel_path: str | Path | None = None) -> int:
    """Seed only when the orders table is empty. Safe to call on startup."""
    if order_count() > 0:
        return 0
    try:
        return seed_orders(excel_path)
    except FileNotFoundError as exc:
        log.warning("Skipping startup seed: %s", exc)
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Voxturn orders from Excel into SQLite.")
    parser.add_argument(
        "excel_path",
        nargs="?",
        default=None,
        help="Path to the orders .xlsx file (defaults to EXCEL_DATA_PATH from .env).",
    )
    args = parser.parse_args()
    count = seed_orders(args.excel_path)
    print(f"Seeded {count} order rows.")


if __name__ == "__main__":
    main()
