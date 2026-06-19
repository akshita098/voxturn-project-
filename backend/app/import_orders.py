from __future__ import annotations

from pathlib import Path
import argparse

from .database import replace_orders
from .xlsx_reader import read_first_sheet


def import_orders(excel_path: str | Path) -> int:
    sheet = read_first_sheet(excel_path)
    return replace_orders(sheet.rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Voxturn customer order Excel data.")
    parser.add_argument("excel_path", help="Path to customer_order_tracking .xlsx file")
    args = parser.parse_args()

    count = import_orders(args.excel_path)
    print(f"Imported {count} order rows.")


if __name__ == "__main__":
    main()
