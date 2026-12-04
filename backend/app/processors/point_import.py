"""Read a BMS point-list export (CSV, TXT, XLSX, XLSM) into point records with duplicate detection.

Identity of a point is (normalised name, device, object reference). A repeat of the same identity is a duplicate and
skipped; the same normalised name on a different device / object is kept and flagged so a person can check it."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..document_processing.pdf_text import DocumentError
from ..document_processing.pointlist import norm
from . import csv_processor, excel_processor

HEADER_WORDS = r"^(point|points|name|point name|object name|tag|description|device|object|object type|instance|units?|type)$"
COLS = {
    "name": r"^(point ?name|object ?name|name|point|tag|bms ?name|point id)$",
    "description": r"descr|^comment",
    "device": r"^device|controller|^dev\b|^panel",
    "object_type": r"object ?type|^type$|^obj ?type",
    "object_instance": r"instance|^inst",
    "units": r"^units?$|^eng.*units?",
    "direction": r"^dir|^r\/?w$|access",
    "equipment": r"^equip|^system$|^asset",
}


@dataclass
class ImportedPoint:
    name: str
    normalised_name: str
    description: str | None = None
    device: str = ""
    object_type: str | None = None
    object_instance: str | None = None
    object_ref: str = ""
    units: str | None = None
    direction: str | None = None
    equipment: str | None = None
    is_duplicate: bool = False

    @property
    def identity(self) -> tuple[str, str, str]:
        return (self.normalised_name, self.device, self.object_ref)


@dataclass
class ParsedPointList:
    points: list[ImportedPoint] = field(default_factory=list)
    rows: int = 0
    duplicates: list[str] = field(default_factory=list)
    name_collisions: list[str] = field(default_factory=list)
    blank: int = 0
    text: str = ""


def _rows(data: bytes, ext: str, name: str) -> tuple[list[dict[str, str]], str]:
    if ext in (".xlsx", ".xlsm", ".xls"):
        text = excel_processor.point_list_text(data, name)
        rows = excel_processor.table(data, name)
    else:
        text = csv_processor.text(data)
        rows = csv_processor.table(text)
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    cells = [c.strip().strip('"').lower() for c in re.split(r"[,\t;|]", first)]
    if not any(re.match(HEADER_WORDS, c) for c in cells):
        # no header row: every line is a point, first column is its name (what the original matcher assumed)
        rows = [{"name": re.split(r"[,\t;|]", ln)[0].replace('"', "").strip()} for ln in text.splitlines() if ln.strip()]
    return rows, text


def _pick(headers: list[str]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for key, pat in COLS.items():
        out[key] = next((h for h in headers if re.search(pat, h, re.I)), None)
    if out["name"] is None and headers:
        out["name"] = headers[0]
    return out


_CHECKLIST_MARKS = (r"veritas", r"da28 coverage", r"coverage %", r"section\(s\)", r"mapping rationale", r"piccadilly response")


def is_checklist(text: str) -> bool:
    """A VERITAS-style coverage checklist (items answered against a standard), not a BMS point export."""
    head = text[:20000].lower()
    return sum(1 for m in _CHECKLIST_MARKS if re.search(m, head)) >= 2


def parse(data: bytes, ext: str, filename: str = "") -> ParsedPointList:
    rows, text = _rows(data, ext, filename)
    if is_checklist(text):
        raise DocumentError("This workbook is a coverage checklist (for example VERITAS items answered against AIRAH "
                            "DA28), not a BMS point list, so it was not imported as points. Upload the BMS point export "
                            "(CSV or Excel with one point per row) instead.")
    res = ParsedPointList(rows=len(rows), text=text)
    if not rows:
        raise DocumentError("No points found in the file.")
    cols = _pick(list(rows[0].keys()))
    seen: set[tuple[str, str, str]] = set()
    names: dict[str, int] = {}

    def get(r: dict[str, str], key: str) -> str | None:
        c = cols.get(key)
        v = (r.get(c) or "").strip() if c else ""
        return v[:300] or None

    for r in rows:
        name = get(r, "name")
        if not name:
            res.blank += 1
            continue
        nn = norm(name)[:300]
        if not nn:
            res.blank += 1
            continue
        device = (get(r, "device") or "")[:120]
        otype, inst = get(r, "object_type"), get(r, "object_instance")
        p = ImportedPoint(name=name, normalised_name=nn, description=get(r, "description"), device=device,
                          object_type=otype[:40] if otype else None, object_instance=inst[:40] if inst else None,
                          object_ref=(f"{otype or ''}:{inst}" if inst else "")[:160], units=(get(r, "units") or None),
                          direction=(get(r, "direction") or "")[:8] or None, equipment=get(r, "equipment"))
        if p.identity in seen:
            res.duplicates.append(name)
            continue
        seen.add(p.identity)
        if nn in names:
            p.is_duplicate = True
            res.name_collisions.append(name)
        names[nn] = names.get(nn, 0) + 1
        res.points.append(p)
    return res
