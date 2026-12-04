"""Point workbooks (matrix_uploads), framework point mappings and the site's BMS point register.

AIRAH and G36 are kept apart: each framework has its own active matrix and its own point_mappings rows."""
from __future__ import annotations

import csv
import io
import re
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy.orm import Session

from ..core.errors import NotFound, ValidationFailed
from ..core.security import Actor
from ..document_processing.matrix import totals_differences
from ..document_processing.pointlist import match_point_list
from ..engines import reference as ref
from ..engines.airah import default_workbook, fresh_status, load_wb, site_status_from_wb
from ..engines.ashrae_g36 import apply_g36_status
from ..models import BmsPoint, Building, BuildingDocument, MatrixUpload, PointMapping
from ..models.base import FRAMEWORKS, utcnow
from ..processors.point_import import ParsedPointList
from ..repositories import AuditRepository, BmsPointRepository, MappingRepository, MatrixRepository
from ..schemas.points import MappingsOut, MappingsUpdate, PointCounts, PointImportResult, PointRow, VerifyRequest
from .engine_inputs import save_statuses, statuses, workbook


def unmapped(framework: str, wb: dict | None = None) -> dict[str, dict]:
    W = wb or default_workbook(framework)
    return {p["tag"]: {"s": 0, "ref": "", "user": False, "auto": False} for p in W["P"]}


def initial_statuses(b: Building, framework: str) -> tuple[dict[str, dict], str]:
    """New buildings start with every point Not mapped. Only the demonstration building takes the original sample
    statuses (sampleStatus / sampleStatusG36)."""
    if b.is_demo:
        return fresh_status(framework, default_workbook(framework)), "demo"
    return unmapped(framework), "default"


def init_framework(db: Session, b: Building, framework: str) -> MatrixUpload:
    m = MatrixRepository(db).add(MatrixUpload(building_id=b.id, framework=framework, source="default", workbook=None,
                                              clause_status={}, summary={}, is_active=True))
    st, method = initial_statuses(b, framework)
    save_statuses(db, b.id, framework, st, method=method, replace=True)
    return m


def active_matrix(db: Session, b: Building, framework: str) -> MatrixUpload:
    m = MatrixRepository(db).active(b.id, framework)
    return m if m is not None else init_framework(db, b, framework)


def reset(db: Session, b: Building, framework: str, actor: Actor) -> MatrixUpload:
    repo = MatrixRepository(db)
    m = repo.activate(MatrixUpload(building_id=b.id, framework=framework, source="default", workbook=None,
                                   clause_status={}, summary={"reset": True}))
    st, method = initial_statuses(b, framework)
    save_statuses(db, b.id, framework, st, method=method, replace=True, actor=actor.id)
    AuditRepository(db).record(actor, "reset", "matrix", m.id, b.id, {"framework": framework})
    return m


def load_airah_matrix(db: Session, b: Building, wb: dict, doc: BuildingDocument | None, source: str,
                      actor: Actor) -> tuple[MatrixUpload, dict]:
    """A filled AIRAH matrix replaces the workbook and takes the statuses from its Site object / Verified columns."""
    st = site_status_from_wb(load_wb(wb))
    k = sum(1 for v in st.values() if v["s"] > 0)
    verified = sum(1 for v in st.values() if v["s"] == 2)
    # Empty templates (e.g. AIRAH specs with blank Site object reference) must never replace a filled matrix —
    # that is what produced overall ~25 / Sensor 0/82 after a good import-defaults.
    if k < 10:
        raise ValidationFailed(
            f"This AIRAH matrix has only {k} site-mapped point(s). "
            "Use a filled BMS_Points.xlsx (Site object reference column), "
            "or leave the BMS points slot empty to keep the built-in defaults.")
    summary: dict[str, Any] = {"points": len(wb["P"]), "strategies": len(wb["S"]), "links": len(wb["L"]),
                               "referenced": k, "verified": verified, "mapped": k}
    diffs = totals_differences(wb, wb.get("totals") or {})
    if diffs:
        summary["totals_differences"] = diffs
    m = MatrixRepository(db).activate(MatrixUpload(building_id=b.id, framework="AIRAH", source=source[:300],
                                                   document_id=doc.id if doc else None, workbook=wb, clause_status={},
                                                   summary=summary))
    save_statuses(db, b.id, "AIRAH", st, method="matrix", replace=True, actor=actor.id)
    AuditRepository(db).record(actor, "upload", "matrix", m.id, b.id, {"framework": "AIRAH", **summary})
    return m, summary


def load_g36_workbook(db: Session, b: Building, res: dict, doc: BuildingDocument | None, source: str,
                      actor: Actor) -> tuple[MatrixUpload, dict]:
    """A G36 point-mapping workbook sets point statuses and clause test results (applyG36Status). As in the original,
    a clause marked passed promotes its mapped points to verified (commissioning evidence; see docs/VALIDATION.md)."""
    cur = active_matrix(db, b, "G36")
    wb_json = cur.workbook
    st, cst = apply_g36_status(workbook(cur, "G36"), res)
    W = workbook(cur, "G36")
    k = sum(1 for p in W["P"] if p.get("g36") and 0 < st[p["tag"]]["s"] < 3)
    summary = {"points": res["n"], "mapped": k, "clauses": len(res["cst"]),
               "verified": sum(1 for v in st.values() if v["s"] == 2)}
    m = MatrixRepository(db).activate(MatrixUpload(building_id=b.id, framework="G36", source=source[:300],
                                                   document_id=doc.id if doc else None, workbook=wb_json, clause_status=cst,
                                                   summary=summary))
    save_statuses(db, b.id, "G36", st, method="g36_workbook", replace=True, actor=actor.id)
    AuditRepository(db).record(actor, "upload", "matrix", m.id, b.id, {"framework": "G36", **summary})
    return m, summary


# ---------------------------------------------------------------- mappings

def mappings_out(db: Session, b: Building, framework: str) -> MappingsOut:
    m = active_matrix(db, b, framework)
    W = load_wb(workbook(m, framework))
    rows_db = MappingRepository(db).by_tag(b.id, framework)
    cnt = [0, 0, 0, 0]
    rows = []
    for p in W["P"]:
        r = rows_db.get(p["tag"])
        s = r.status if r else 0
        cnt[s] += 1
        rows.append(PointRow(mapping_id=r.id if r else None, id=p.get("id"), tag=p["tag"], stag=p.get("stag"), eq0=p.get("eq0"),
                             g36=bool(p.get("g36")), desc=str(p.get("desc") or ""), note=p.get("note") or None,
                             eq=str(p.get("eq") or ""), sub=str(p.get("sub") or ""), obj=str(p.get("obj") or ""),
                             dir=str(p.get("dir") or ""), nR=p["nR"], nW=p["nW"], uses=p["uses"], s=s,
                             ref=r.ref if r else "", user=bool(r and r.user), auto=bool(r and r.auto),
                             method=r.method if r else "default", bms_point_id=r.bms_point_id if r else None,
                             verified_by=r.verified_by if r else None, verified_at=r.verified_at if r else None))
    rw = sum(1 for p in W["P"] if re.search(r"R\s*\+\s*W|RW", str(p.get("dir") or ""), re.I))
    w = sum(1 for p in W["P"] if re.search(r"W", str(p.get("dir") or ""), re.I)) - rw
    g36_mapped = sum(1 for p in W["P"] if p.get("g36") and 0 < (rows_db[p["tag"]].status if p["tag"] in rows_db else 0) < 3) \
        if framework == "G36" else None
    return MappingsOut(framework=framework, source=m.source, default_file=ref.BASES[framework]["file"],
                       counts=PointCounts(verified=cnt[2], mapped=cnt[1], missing=cnt[0], na=cnt[3],
                                          read=len(W["P"]) - w - rw, write=w, read_write=rw),
                       g36_mapped=g36_mapped, clause_statuses=len(m.clause_status or {}), points=rows)


def update_mappings(db: Session, b: Building, framework: str, body: MappingsUpdate, actor: Actor) -> None:
    """A status change marks the point as user-set; a site reference on an unmapped point maps it (as the register did)."""
    m = active_matrix(db, b, framework)
    tags = {p["tag"] for p in workbook(m, framework)["P"]}
    st = statuses(db, b.id, framework)
    links: dict[str, uuid.UUID | None] = {}
    points = BmsPointRepository(db)
    for it in body.items:
        if it.tag not in tags:
            raise ValidationFailed(f"{it.tag} is not a {framework} point of the active matrix.")
        cur = st.setdefault(it.tag, {"s": 0, "ref": "", "user": False, "auto": False})
        if it.bms_point_id is not None:
            bp = points.get(b.id, it.bms_point_id)
            links[it.tag] = bp.id
            if it.ref is None:
                it.ref = bp.name
        if it.s is not None:
            cur.update(s=it.s, user=True, auto=False)
        if it.ref is not None:
            cur["ref"] = it.ref
            if it.ref and cur["s"] == 0:
                cur.update(s=1, user=True)
    changed = save_statuses(db, b.id, framework, st, method="manual", actor=actor.id)
    if links:
        rows = MappingRepository(db).by_tag(b.id, framework)
        for tag, pid in links.items():
            rows[tag].bms_point_id = pid
    AuditRepository(db).record(actor, "update", "mapping", None, b.id, {
        "framework": framework, "items": [i.model_dump(exclude_none=True) for i in body.items],
        "status_changes": {t: list(v) for t, v in changed.items()}})


def verify(db: Session, b: Building, mapping_id: uuid.UUID, body: VerifyRequest, actor: Actor) -> PointMapping:
    """Record that a person confirmed the point on site: status Verified, who and when."""
    row = MappingRepository(db).get(b.id, mapping_id)
    ref_value = (body.ref if body.ref is not None else row.ref or "").strip()
    if not ref_value:
        raise ValidationFailed("Give the site object reference that was checked before verifying the point.")
    old = row.status
    row.status, row.ref, row.method, row.user, row.auto = 2, ref_value[:300], "manual", True, False
    row.verified_by, row.verified_at = actor.id, utcnow()
    db.flush()
    AuditRepository(db).record(actor, "verify", "mapping", row.id, b.id, {
        "framework": row.framework, "tag": row.tag, "status": [old, 2], "ref": ref_value, "note": body.note})
    return row


def missing_csv(db: Session, b: Building, framework: str) -> str:
    out = mappings_out(db, b, framework)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["Pt ID", "Tag", "Description", "Subsystem", "Object", "Direction", "Strategies"])
    for p in out.points:
        if p.s == 0:
            w.writerow([p.id, p.tag, p.desc, p.sub, p.obj, p.dir, p.uses])
    return buf.getvalue()


# ---------------------------------------------------------------- BMS point register

def import_points(db: Session, b: Building, doc: BuildingDocument, parsed: ParsedPointList, duplicate_file: bool,
                  frameworks: Sequence[str], actor: Actor) -> PointImportResult:
    """Store the BMS points and match them to the framework tags (the original ptFile matcher). A matched tag becomes
    Mapped with the site point as its reference; it is never marked Verified by the import."""
    repo = BmsPointRepository(db)
    existing = repo.by_identity(b.id)
    names = {k[0] for k in existing}
    created, already = 0, 0
    by_name: dict[str, BmsPoint] = {p.name: p for p in existing.values()}
    for p in parsed.points:
        if p.identity in existing:
            already += 1
            continue
        row = BmsPoint(building_id=b.id, name=p.name, normalised_name=p.normalised_name, description=p.description,
                       device=p.device, object_type=p.object_type, object_instance=p.object_instance,
                       object_ref=p.object_ref, units=p.units, direction=p.direction, equipment=p.equipment,
                       is_duplicate=p.is_duplicate or p.normalised_name in names, source_document_id=doc.id)
        db.add(row)
        existing[p.identity] = row
        names.add(p.normalised_name)
        by_name.setdefault(p.name, row)
        created += 1
    db.flush()

    matched: dict[str, int] = {}
    msgs: list[str] = []
    for fw in frameworks:
        if fw not in FRAMEWORKS:
            raise ValidationFailed(f"Unknown framework: {fw}")
        m = active_matrix(db, b, fw)
        W = load_wb(workbook(m, fw))
        res = match_point_list(W, statuses(db, b.id, fw), parsed.text)
        save_statuses(db, b.id, fw, res["st"], method="pointlist", actor=actor.id)
        rows = MappingRepository(db).by_tag(b.id, fw)
        for tag, v in res["st"].items():
            bp = by_name.get(v.get("ref") or "")
            if bp is not None and tag in rows and rows[tag].bms_point_id is None:
                rows[tag].bms_point_id = bp.id
        matched[fw] = res["hit"]
        msgs.append(f"{doc.original_filename}: {res['hit']} of {len(W['P'])} {fw} tags matched to {res['points']} BMS points.")
    if parsed.duplicates:
        msgs.append(f"{len(parsed.duplicates)} duplicate row(s) in the file were skipped.")
    if parsed.name_collisions:
        msgs.append(f"{len(parsed.name_collisions)} point name(s) appear on more than one device; flagged for checking.")
    if already:
        msgs.append(f"{already} point(s) were already in the register.")
    AuditRepository(db).record(actor, "import", "bms_points", doc.id, b.id, {
        "created": created, "already": already, "skipped": len(parsed.duplicates), "matched": matched})
    return PointImportResult(document_id=doc.id, duplicate_file=duplicate_file, rows=parsed.rows, created=created,
                             skipped_duplicates=len(parsed.duplicates), already_imported=already,
                             name_collisions=parsed.name_collisions[:200], matched=matched, messages=msgs)


def delete_point(db: Session, b: Building, point_id: uuid.UUID, actor: Actor) -> None:
    repo = BmsPointRepository(db)
    p = repo.get(b.id, point_id)
    AuditRepository(db).record(actor, "delete", "bms_point", p.id, b.id, {"name": p.name})
    repo.delete(p)


def require_framework(value: str) -> str:
    if value not in FRAMEWORKS:
        raise NotFound(f"Unknown framework: {value}")
    return value
