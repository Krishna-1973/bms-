"""Requirement sets imported from a reference workbook (for example a project's G36 requirements list). The embedded G36
catalogue stays the default; an active set replaces it only in the clause-level evidence of later runs. Engine scores,
readiness and savings always use the embedded catalogue (the original methodology).

The workbook is read from the tables already extracted from the stored document. A sheet qualifies when its header row
has a reference column (clause / section / reference / id) and a requirement column (requirement / title / description)."""
from __future__ import annotations

import re
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..core.errors import ValidationFailed
from ..core.security import Actor
from ..models import Building, BuildingDocument, DocumentTable, Project, RequirementSet
from ..repositories import AuditRepository

MAX_ITEMS = 5000
COLS = {
    "ref": r"^(clause|section|ref(erence)?|req(uirement)?\s*(id|no\.?|number|ref)|id|item)\b",
    "title": r"^(title|requirement|description|sequence|clause\s*title|name)\b",
    "text": r"^(text|detail|details|requirement\s*text|specification|notes?)\b",
    "type": r"^(type|category|function)\b",
    "equipment": r"^(equipment|system|applies\s*to|equipment\s*type)\b",
    "points": r"^(points?|tags?|inputs?\s*/?\s*outputs?|i\s*/\s*o|bms\s*points?|required\s*points?)\b",
    "section_name": r"^(section\s*(name|title))\b",
}
_CLAUSE = re.compile(r"(?:G36[-\s§]*)?(5(?:\.\d+){1,5})")
_SPLIT = re.compile(r"[,;\n/]+|\s{2,}")


def _header(row: list) -> dict[str, int]:
    found: dict[str, int] = {}
    for i, cell in enumerate(row):
        h = str(cell or "").strip().lower()
        if not h:
            continue
        for key, rx in COLS.items():
            if key not in found and re.search(rx, h):
                found[key] = i
                break
    return found


def parse_rows(rows: list[list], framework: str) -> list[dict]:
    """Items from one table (header row first). Rows without a reference or title are skipped."""
    header = next(((i, c) for i, c in ((i, _header(r)) for i, r in enumerate(rows[:10]))
                   if "ref" in c and ("title" in c or "text" in c)), None)
    if header is None:
        return []
    hi, cols = header
    items: list[dict] = []
    seen: set[str] = set()

    def cell(r: list, k: str) -> str:
        i = cols.get(k)
        return str(r[i]).strip() if i is not None and i < len(r) and r[i] is not None else ""

    for r in rows[hi + 1:]:
        raw_ref, title = cell(r, "ref"), cell(r, "title") or cell(r, "text")
        if not raw_ref or not title:
            continue
        m = _CLAUSE.search(raw_ref) if framework == "G36" else None
        ref = m.group(1) if m else raw_ref[:60]
        if ref in seen:
            continue
        seen.add(ref)
        parts = ref.split(".")
        items.append({
            "ref": ref, "section": ".".join(parts[:2]) if m else "", "section_name": cell(r, "section_name"),
            "title": title[:300], "text": cell(r, "text")[:2000], "type": cell(r, "type")[:80],
            "equipment": [x.strip() for x in _SPLIT.split(cell(r, "equipment")) if x.strip()][:12],
            "points": [x.strip() for x in _SPLIT.split(cell(r, "points")) if x.strip()][:60],
        })
        if len(items) >= MAX_ITEMS:
            break
    return items


def import_set(db: Session, b: Building, project: Project, doc: BuildingDocument, framework: str, actor: Actor,
               name: str | None = None, sheet: str | None = None) -> RequirementSet:
    if doc.building_id != b.id:
        raise ValidationFailed("The document belongs to another building.")
    q = select(DocumentTable).where(DocumentTable.document_id == doc.id, DocumentTable.building_id == b.id)
    if sheet:
        q = q.where(DocumentTable.sheet == sheet)
    best: tuple[list[dict], str | None] = ([], None)
    for t in db.scalars(q.order_by(DocumentTable.ordinal)):
        items = parse_rows(list(t.rows or []), framework)
        if len(items) > len(best[0]):
            best = (items, t.sheet)
    items, found_sheet = best
    if not items:
        raise ValidationFailed("No requirement table found: the workbook needs a header row with a reference column "
                               "(clause / section / reference / id) and a requirement column (requirement / title / "
                               "description). Reprocess the document if it has no tables yet.")
    version = int(db.scalar(select(func.max(RequirementSet.version)).where(
        RequirementSet.project_id == project.id, RequirementSet.framework == framework)) or 0) + 1
    db.execute(update(RequirementSet).where(RequirementSet.project_id == project.id, RequirementSet.framework == framework)
               .values(active=False))
    rs = RequirementSet(building_id=b.id, project_id=project.id, document_id=doc.id, framework=framework, version=version,
                        name=(name or doc.original_filename)[:300], sheet=found_sheet, active=True, n_items=len(items),
                        items=items, actor=actor.id)
    db.add(rs)
    db.flush()
    AuditRepository(db).record(actor, "import", "requirement_set", rs.id, b.id, {
        "framework": framework, "version": version, "items": len(items), "document": str(doc.id), "sheet": found_sheet})
    return rs


def set_active(db: Session, b: Building, rs: RequirementSet, active: bool, actor: Actor) -> RequirementSet:
    if active:
        db.execute(update(RequirementSet).where(RequirementSet.project_id == rs.project_id,
                                                RequirementSet.framework == rs.framework).values(active=False))
    rs.active = active
    db.flush()
    AuditRepository(db).record(actor, "activate" if active else "deactivate", "requirement_set", rs.id, b.id,
                               {"framework": rs.framework, "version": rs.version})
    return rs


def get(db: Session, b: Building, set_id: uuid.UUID) -> RequirementSet:
    from ..core.errors import NotFound
    rs = db.get(RequirementSet, set_id)
    if rs is None or rs.building_id != b.id:
        raise NotFound("Requirement set not found")
    return rs
