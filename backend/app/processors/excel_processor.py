"""Excel workbooks (.xlsx, .xlsm via openpyxl; legacy .xls via xlrd): the AIRAH DA28 matrix, the ASHRAE G36 mapping
workbook, and tabular point lists."""
from __future__ import annotations

import re

from ..document_processing.matrix import _sheets, is_airah_matrix_workbook, is_g36_workbook, read_g36_status, read_matrix

__all__ = ["is_airah_matrix_workbook", "is_g36_workbook", "read_g36_status", "read_matrix", "table", "point_list_text"]


def table(data: bytes, name: str = "") -> list[dict[str, str]]:
    """The first sheet with a header row as {header: value} rows (headers lower-cased)."""
    sheets = _sheets(data, name)
    for rows in sheets.values():
        hi = next((i for i, r in enumerate(rows) if r and sum(1 for c in r if c not in (None, "")) >= 1), -1)
        if hi < 0:
            continue
        head = [re.sub(r"\s+", " ", str(c or "")).strip().lower() for c in rows[hi]]
        out = []
        for r in rows[hi + 1:]:
            if not r or not any(c not in (None, "") for c in r):
                continue
            out.append({head[i] or f"col{i + 1}": "" if c is None else str(c).strip() for i, c in enumerate(r[:len(head)])})
        return out
    return []


def point_list_text(data: bytes, name: str = "") -> str:
    """A point-list workbook as the comma-separated text the original point-list matcher reads (first column = name)."""
    sheets = _sheets(data, name)
    rows = next(iter(sheets.values()), [])

    def cell(c: object) -> str:
        return re.sub(r"[,;\t\"]+", " ", "" if c is None else str(c)).strip()

    return "\n".join(",".join(cell(c) for c in r) for r in rows if r and any(c not in (None, "") for c in r))
