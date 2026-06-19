from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zipfile import ZipFile
import re
import xml.etree.ElementTree as ET


NS = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


@dataclass(frozen=True)
class SheetData:
    headers: list[str]
    rows: list[dict[str, Any]]


def read_first_sheet(path: str | Path) -> SheetData:
    """Read a simple .xlsx first sheet without external dependencies."""
    xlsx_path = Path(path)
    if not xlsx_path.exists():
        raise FileNotFoundError(f"Excel file not found: {xlsx_path}")

    with ZipFile(xlsx_path) as zf:
        shared_strings = _read_shared_strings(zf)
        sheet_xml = zf.read("xl/worksheets/sheet1.xml")

    root = ET.fromstring(sheet_xml)
    sheet_data = root.find("main:sheetData", NS)
    if sheet_data is None:
        return SheetData(headers=[], rows=[])

    parsed_rows: list[list[Any]] = []
    max_width = 0
    for row in sheet_data.findall("main:row", NS):
        values: dict[int, Any] = {}
        for cell in row.findall("main:c", NS):
            ref = cell.attrib.get("r", "")
            col_idx = _column_index(ref)
            values[col_idx] = _cell_value(cell, shared_strings)
        if values:
            width = max(values) + 1
            max_width = max(max_width, width)
            parsed_rows.append([values.get(i) for i in range(width)])

    if not parsed_rows:
        return SheetData(headers=[], rows=[])

    headers = [str(value).strip() if value is not None else "" for value in parsed_rows[0]]
    headers.extend([f"column_{i}" for i in range(len(headers), max_width)])

    records: list[dict[str, Any]] = []
    for raw_row in parsed_rows[1:]:
        row = raw_row + [None] * (len(headers) - len(raw_row))
        records.append({headers[i]: row[i] for i in range(len(headers)) if headers[i]})

    return SheetData(headers=headers, rows=records)


def _read_shared_strings(zf: ZipFile) -> list[str]:
    try:
        xml_bytes = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []

    root = ET.fromstring(xml_bytes)
    values: list[str] = []
    for si in root.findall("main:si", NS):
        text_parts = [node.text or "" for node in si.findall(".//main:t", NS)]
        values.append("".join(text_parts))
    return values


def _cell_value(cell: ET.Element, shared_strings: list[str]) -> Any:
    value_node = cell.find("main:v", NS)
    if value_node is None or value_node.text is None:
        return None

    raw_value = value_node.text
    if cell.attrib.get("t") == "s":
        return shared_strings[int(raw_value)]

    if re.fullmatch(r"-?\d+", raw_value):
        return int(raw_value)
    if re.fullmatch(r"-?\d+\.\d+", raw_value):
        return float(raw_value)
    return raw_value


def _column_index(cell_ref: str) -> int:
    letters = "".join(ch for ch in cell_ref if ch.isalpha()).upper()
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch) - ord("A") + 1)
    return index - 1
