"""Uploaded documents: validate, store (object storage, opaque key), extract text per page, and apply the content the
way the original upload handlers did (bills merge into the bill text, a manual fills the site fields, a matrix sets
the point statuses, a point list maps tags)."""
from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import update
from sqlalchemy.orm import Session

from ..core.database import track_stored_object
from ..core.errors import ValidationFailed
from ..core.security import Actor
from ..document_intelligence import classify as di_classify
from ..document_intelligence import extract as di_extract
from ..document_intelligence import pipeline
from ..document_processing.bills import (
    merge_electricity,
    merge_gas,
    merge_water,
    parse_bill_text,
    parse_bills,
    parse_gas,
    parse_gas_text,
    parse_water,
    parse_water_text,
)
from ..document_processing.dates import month_key
from ..document_processing.pdf_text import DocumentError
from ..engines import reference as ref
from ..engines.jsutil import Fmt, isfin
from ..models import Building, BuildingDocument, DocumentChunk, EquipmentItem, ExtractedDocumentData
from ..models.document import INPUT_KINDS, REFERENCE_KINDS
from ..processors import excel_processor, manual_processor, point_import, validation
from ..repositories import AuditRepository, DocumentRepository, EquipmentRepository, ExtractedDataRepository
from ..schemas.points import PointImportResult
from . import points_service, profile_service
from .storage import get_storage, new_key

KIND = {"electricity": "electricity_bill", "gas": "gas_bill", "water": "water_bill"}


@dataclass
class Intake:
    document: BuildingDocument
    upload: validation.ValidatedUpload
    duplicate: bool
    pages: list[str]
    content: di_extract.Extracted | None = None

    @property
    def is_pdf(self) -> bool:
        return self.upload.content_type == validation.PDF

    @property
    def text(self) -> str:
        return "".join(self.pages)

    def as_file(self) -> dict:
        """The {name, pdf, text, pages} shape the original bill / manual parsers take."""
        return {"name": self.document.original_filename, "pdf": self.is_pdf, "text": self.text, "pages": self.pages}


@dataclass
class Outcome:
    documents: list[BuildingDocument] = field(default_factory=list)
    duplicates: list[uuid.UUID] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    toast: str = ""


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _read(u: validation.ValidatedUpload) -> tuple[list[str], int | None, str, di_extract.Extracted]:
    """Text per page for the original parsers (a workbook has none; a text file is one page), plus the full content
    (segments and tables) for indexing."""
    ex = di_extract.extract(u)
    if u.content_type == validation.PDF:
        return ex.pages, ex.page_count, ex.method, ex
    if u.ext in validation.WORKBOOK_EXT:
        return [], None, "workbook", ex
    return ex.pages[:1] or [ex.text], 1, ex.method, ex


def _index(db: Session, doc: BuildingDocument, ex: di_extract.Extracted | None,
           cls: di_classify.Classification | None = None) -> None:
    if ex is None:
        return
    pipeline.store(db, doc, ex, cls)
    pipeline.schedule_embedding(db, doc)


def intake(db: Session, b: Building, kind: str, filename: str, data: bytes) -> Intake:
    """Validate and store an upload, read it and index it. The same file (SHA-256) uploaded again reuses the stored
    document."""
    u = validation.validate(kind, filename, data)
    repo = DocumentRepository(db)
    existing = repo.by_sha256(b.id, u.sha256)
    if existing is not None:
        pages = list(existing.pages or [])
        ex = None
        if (not pages and u.ext not in validation.WORKBOOK_EXT) or not pipeline.has_chunks(db, existing.id):
            got, _, _, ex = _read(u)
            pages = pages or got
            _index(db, existing, ex)
        return Intake(existing, u, True, pages, ex)
    pages, count, method, ex = _read(u)
    key = new_key("documents", b.id, u.ext)
    get_storage().put(key, u.data, u.content_type)
    track_stored_object(db, key)
    doc = repo.add(BuildingDocument(building_id=b.id, kind=kind, original_filename=u.original_filename,
                                    safe_filename=u.safe_filename, storage_key=key, content_type=u.content_type,
                                    size_bytes=u.size, sha256=u.sha256, status="extracted", page_count=count,
                                    pages=pages, summary={"text_method": method}))
    _index(db, doc, ex)
    return Intake(doc, u, False, pages, ex)


def _dup_warning(i: Intake) -> str:
    return (f"{i.document.original_filename} was already uploaded on {i.document.created_at:%d %b %Y %H:%M}; "
            "the stored copy was used.")


# ---------------------------------------------------------------- utility bills

def _sources(utility: str, i: Intake) -> dict[str, dict]:
    """The periods one uploaded file contributed, with the raw quantity and unit as read (for the bill tables)."""
    out: dict[str, dict] = {}
    did = i.document.id
    if not i.is_pdf:
        parse = {"electricity": parse_bills, "gas": parse_gas, "water": parse_water}[utility]
        for r in parse(i.text)["rows"]:
            out[str(r.get("month") or "")] = {"document_id": did}
        return out
    pt = {"electricity": parse_bill_text, "gas": parse_gas_text, "water": parse_water_text}[utility]
    qty = {"electricity": "kwh", "gas": "kwh", "water": "kl"}[utility]
    pages = i.pages or [i.text]
    bills = [pt("\n".join(pages), i.document.original_filename)]
    if len(pages) > 1:
        per = [x for x in (pt(p, i.document.original_filename) for p in pages) if x["month"] and isfin(x[qty])]
        if len(per) >= 2 and len({x["month"] for x in per}) == len(per):
            bills = per
    for x in bills:
        if x["month"] and isfin(x[qty]):
            out[x["month"]] = {"document_id": did, "raw_value": x.get("raw"), "raw_unit": x.get("unit"),
                               "notes": f"not found on the bill: {', '.join(x['miss'])}" if x.get("miss") else None}
    return out


def upload_bills(db: Session, b: Building, utility: str, files: Sequence[tuple[str, bytes]], actor: Actor) -> Outcome:
    if not files:
        raise ValidationFailed("No file uploaded.")
    out = Outcome()
    p = b.profile
    intakes: list[Intake] = []
    for name, data in files:
        try:
            i = intake(db, b, KIND[utility], name, data)
        except DocumentError as e:
            out.messages.append(f"<b>{_esc(name)}</b>: {_esc(str(e) or 'could not read')}")
            continue
        intakes.append(i)
        out.documents.append(i.document)
        if i.duplicate:
            out.duplicates.append(i.document.id)
            out.warnings.append(_dup_warning(i))
    if not intakes:
        out.toast = "Could not read the file" + ("s" if len(files) > 1 else "")
        return out
    F = Fmt(p.currency)
    fl = [i.as_file() for i in intakes]
    if utility == "electricity":
        res = merge_electricity(p.bill_text or "", fl, ref.sample_site()["bills_csv"], F)
    elif utility == "gas":
        res = merge_gas(p.gas_text or "", fl, F)
    else:
        res = merge_water(p.water_text or "", fl, F)
    setattr(p, profile_service.TEXT_FIELD[utility], res["text"])
    out.messages += res["messages"]
    out.toast = res["toast"]
    src: dict[str, dict] = {}
    for i in intakes:
        for period, s in _sources(utility, i).items():
            src.setdefault(period, s)
            src.setdefault(month_key(period) or period, s)
    b.banner = None
    profile_service.refill(p)
    profile_service.sync_bills(db, b, (utility,), {utility: src})
    for i in intakes:
        i.document.summary = {**(i.document.summary or {}), "utility": utility,
                              "periods": sorted(k for k, v in _sources(utility, i).items())}
    AuditRepository(db).record(actor, "upload", KIND[utility], None, b.id, {
        "documents": [str(i.document.id) for i in intakes], "duplicates": [str(d) for d in out.duplicates],
        "toast": res["toast"]})
    return out


def set_bill_text(db: Session, b: Building, utility: str, text: str, actor: Actor) -> None:
    p = b.profile
    attr = profile_service.TEXT_FIELD[utility]
    old = getattr(p, attr) or ""
    setattr(p, attr, text)
    b.banner = None
    profile_service.refill(p)
    profile_service.sync_bills(db, b, (utility,))
    AuditRepository(db).record(actor, "update" if text.strip() else "delete", f"{utility}_bills", None, b.id,
                               {"chars": [len(old), len(text)]})


# ---------------------------------------------------------------- manual

def apply_manual_facts(db: Session, b: Building, pages: list[str], doc: BuildingDocument | None, source_name: str) -> tuple[int, int]:
    """Replace the extracted facts and the manual-sourced equipment with what this manual text gives."""
    facts = manual_processor.extract_facts(pages, source_name, b.profile.currency)
    ExtractedDataRepository(db).replace_for_source(b.id, [
        ExtractedDocumentData(building_id=b.id, document_id=doc.id if doc else None, source_name=source_name[:300],
                              field=f.field, category=f.category, value=f.value[:2000], numeric_value=f.numeric_value,
                              unit=f.unit, page=f.page, quote=f.quote, method=f.method[:60], confidence=f.confidence)
        for f in facts])
    eq = manual_processor.extract_equipment(pages)
    EquipmentRepository(db).clear_from_manual(b.id)
    db.add_all([EquipmentItem(building_id=b.id, equipment_type=e.equipment_type, name=e.name, quantity=e.quantity,
                              capacity=e.capacity, capacity_unit=e.capacity_unit, source="manual",
                              document_id=doc.id if doc else None, page=e.page, quote=e.quote, confidence=e.confidence,
                              verification_status="unverified") for e in eq])
    db.flush()
    return len(facts), len(eq)


def apply_manual(db: Session, b: Building, doc: BuildingDocument, pages: list[str], actor: Actor) -> tuple[int, int]:
    """Make this document the building's manual (the original manFile handler) and record its facts."""
    t = "".join(pages).strip()
    if not t:
        raise DocumentError("No text found. A scanned PDF needs OCR first.")
    p = b.profile
    p.manual_text, p.manual_name, p.user_fields = t, doc.original_filename, []
    p.manual_document_id = doc.id
    profile_service.refill(p)
    if p.site_name:
        b.name = p.site_name[:200]
    b.banner = None
    nf, ne = apply_manual_facts(db, b, pages, doc, doc.original_filename)
    # Cover-page address (and similar site facts) go on the profile so reports show Location from the BMS manual.
    from ..document_processing.manual import parse_site
    site = parse_site("".join(pages), doc.original_filename)
    if site.get("address") and "address" not in set(p.user_fields or []):
        p.address = str(site["address"])[:300]
    doc.summary = {**(doc.summary or {}), "facts": nf, "equipment": ne}
    AuditRepository(db).record(actor, "upload", "manual", doc.id, b.id, {"facts": nf, "equipment": ne})
    return nf, ne


SITE_PREVIEW_FACTS = ("name", "currency", "area", "hours", "rate", "annual_kwh")


def site_preview(filename: str, data: bytes) -> dict:
    """What the manual states for the site form, with the page and quote it came from. Nothing is stored: the form uses
    this to fill its fields as soon as a manual is chosen. A field the manual does not state is simply absent."""
    u = validation.validate("manual", filename, data)
    pages, _, _, _ = _read(u)
    if not "".join(pages).strip():
        raise DocumentError("No text found. A scanned PDF needs OCR first.")
    facts = {f.field: f for f in manual_processor.extract_facts(pages, u.original_filename) if f.field in SITE_PREVIEW_FACTS}
    site: dict[str, dict] = {}
    for k, f in facts.items():
        v: object = f.numeric_value if f.numeric_value is not None else f.value
        site[k] = {"value": v, "unit": f.unit, "confidence": f.confidence, "page": f.page, "quote": f.quote}
    return {"filename": u.original_filename, "site": site,
            "missing": [k for k in SITE_PREVIEW_FACTS if k not in site and k != "currency"]}


def upload_manual(db: Session, b: Building, filename: str, data: bytes, actor: Actor) -> Outcome:
    i = intake(db, b, "manual", filename, data)
    nf, ne = apply_manual(db, b, i.document, i.pages, actor)
    out = Outcome(documents=[i.document], toast=f"Loaded {i.document.original_filename}",
                  messages=[f"{nf} facts and {ne} equipment items read from the manual. Review and confirm them under "
                            "Extracted facts."])
    if i.duplicate:
        out.duplicates.append(i.document.id)
        out.warnings.append(_dup_warning(i))
    return out


def queue_manual(db: Session, b: Building, filename: str, data: bytes) -> BuildingDocument:
    """Store a (large) manual now and read it in the background: the document is 'processing' until the task ends."""
    u = validation.validate("manual", filename, data)
    repo = DocumentRepository(db)
    existing = repo.by_sha256(b.id, u.sha256)
    if existing is not None:
        existing.status, existing.error = "processing", None
        return existing
    key = new_key("documents", b.id, u.ext)
    get_storage().put(key, u.data, u.content_type)
    track_stored_object(db, key)
    return repo.add(BuildingDocument(building_id=b.id, kind="manual", original_filename=u.original_filename,
                                     safe_filename=u.safe_filename, storage_key=key, content_type=u.content_type,
                                     size_bytes=u.size, sha256=u.sha256, status="processing", pages=[], summary={}))


def process_queued(db: Session, document_id: uuid.UUID, actor: Actor) -> BuildingDocument:
    """Read a stored document: extract, OCR where needed, classify (kind 'auto'), chunk and index. A queued manual is
    then applied as the building's manual; reference documents are only indexed."""
    from ..repositories import BuildingRepository
    doc = db.get(BuildingDocument, document_id)
    if doc is None:
        raise ValidationFailed("Document not found")
    b = BuildingRepository(db).get(doc.building_id)
    doc.status, doc.error = "processing", None
    db.commit()  # reading and OCR can take minutes; SQLite allows one writer
    try:
        u = validation.validate(doc.kind, doc.original_filename, get_storage().get(doc.storage_key))
        pages, count, method, ex = _read(u)
        doc.pages, doc.page_count = pages, count
        doc.summary = {**(doc.summary or {}), "text_method": method}
        cls = None
        if (doc.summary or {}).get("kind_hint") == "auto":
            cls = di_classify.classify(ex, doc.original_filename)
            if cls.kind in REFERENCE_KINDS:
                doc.kind = cls.kind
        if doc.kind == "manual":
            apply_manual(db, b, doc, pages, actor)
        pipeline.store(db, doc, ex, cls)
        if cls is not None and (cls.suggested_input_kind or cls.confidence < 0.5) and doc.status != "requires_review":
            doc.status = "requires_review"
        pipeline.schedule_embedding(db, doc)
    except Exception as e:  # noqa: BLE001 - recorded on the document
        doc.status, doc.error = "failed", str(e)[:2000] or type(e).__name__
    db.flush()
    return doc


# ---------------------------------------------------------------- building documents (any kind)

def store_document(db: Session, b: Building, filename: str, data: bytes, kind: str) -> tuple[BuildingDocument, bool]:
    """Store a reference document for background reading (status uploaded). kind 'auto' is classified when read."""
    vkind = "other" if kind == "auto" else kind
    if vkind not in REFERENCE_KINDS:
        raise ValidationFailed(f"Use 'apply' or the dedicated upload for {kind} documents.")
    u = validation.validate(vkind, filename, data)
    repo = DocumentRepository(db)
    existing = repo.by_sha256(b.id, u.sha256)
    if existing is not None:
        return existing, True
    key = new_key("documents", b.id, u.ext)
    get_storage().put(key, u.data, u.content_type)
    track_stored_object(db, key)
    doc = repo.add(BuildingDocument(building_id=b.id, kind=vkind, original_filename=u.original_filename,
                                    safe_filename=u.safe_filename, storage_key=key, content_type=u.content_type,
                                    size_bytes=u.size, sha256=u.sha256, status="uploaded", pages=[],
                                    summary={"kind_hint": kind}))
    return doc, False


def apply_as(db: Session, b: Building, doc: BuildingDocument, kind: str, actor: Actor) -> list[str]:
    """Apply a stored document as an analysis input (bills, manual, matrix, point list). Only on the user's request."""
    if kind not in INPUT_KINDS:
        raise ValidationFailed(f"{kind} is not an input kind. Use one of: {', '.join(INPUT_KINDS)}.")
    data = get_storage().get(doc.storage_key)
    name = doc.original_filename
    validation.validate(kind, name, data)
    doc.kind = kind
    db.execute(update(DocumentChunk).where(DocumentChunk.document_id == doc.id).values(doc_kind=kind))
    if kind in ("electricity_bill", "gas_bill", "water_bill"):
        out = upload_bills(db, b, kind.split("_")[0], [(name, data)], actor)
        msgs = out.messages + ([out.toast] if out.toast else [])
    elif kind == "manual":
        out = upload_manual(db, b, name, data, actor)
        msgs = out.messages
    elif kind in ("matrix_airah", "matrix_g36"):
        out = upload_matrix(db, b, "G36" if kind == "matrix_g36" else "AIRAH", name, data, actor)
        msgs = out.messages
    else:
        res = import_point_list(db, b, name, data, ("AIRAH", "G36"), actor)
        msgs = [m for m in res.messages if "already uploaded" not in m]
    summary = dict(doc.summary or {})
    summary["applied_as"] = kind
    doc.summary = summary
    if doc.status == "requires_review":
        doc.status = "indexed" if summary.get("embedded") and summary.get("embedded") == summary.get("chunks") else "extracted"
    AuditRepository(db).record(actor, "apply", "document", doc.id, b.id, {"kind": kind})
    return [m for m in msgs if "was already uploaded" not in m]


def set_kind(db: Session, b: Building, doc: BuildingDocument, kind: str, actor: Actor) -> BuildingDocument:
    """Confirm or correct the kind of a reference document (clears requires_review once the content was read)."""
    if kind not in REFERENCE_KINDS:
        raise ValidationFailed(f"Choose a reference kind ({', '.join(REFERENCE_KINDS)}), or apply the document as an input.")
    old = doc.kind
    doc.kind = kind
    db.execute(update(DocumentChunk).where(DocumentChunk.document_id == doc.id).values(doc_kind=kind))
    summary = dict(doc.summary or {})
    summary["classification"] = {**(summary.get("classification") or {}), "kind": kind, "method": "user", "confidence": 1.0,
                                 "suggested_input_kind": None}
    doc.summary = summary
    if doc.status == "requires_review" and summary.get("chunks"):
        doc.status = "partial" if summary.get("unreadable_pages") else \
            ("indexed" if summary.get("embedded") == summary.get("chunks") else "extracted")
    db.flush()
    AuditRepository(db).record(actor, "update", "document", doc.id, b.id, {"kind": [old, kind]})
    return doc


def reprocess(db: Session, b: Building, doc: BuildingDocument, actor: Actor) -> BuildingDocument:
    """Read and index the stored file again (e.g. after installing Tesseract or the embedding model)."""
    try:
        u = validation.validate(doc.kind, doc.original_filename, get_storage().get(doc.storage_key))
        pages, count, _, ex = _read(u)
        if not doc.pages:
            doc.pages = pages
        doc.page_count = count or doc.page_count
        keep = doc.status
        _index(db, doc, ex)
        if keep == "requires_review" and (doc.summary or {}).get("classification", {}).get("method") != "user" \
                and (doc.summary or {}).get("classification", {}).get("suggested_input_kind"):
            doc.status = "requires_review"
        doc.error = None
    except Exception as e:  # noqa: BLE001 - recorded on the document
        doc.status, doc.error = "failed", str(e)[:2000] or type(e).__name__
    db.flush()
    AuditRepository(db).record(actor, "reprocess", "document", doc.id, b.id, {"status": doc.status})
    return doc


# ---------------------------------------------------------------- matrices and point lists

def upload_matrix(db: Session, b: Building, framework: str, filename: str, data: bytes, actor: Actor) -> Outcome:
    kind = "matrix_g36" if framework == "G36" else "matrix_airah"
    u = validation.validate(kind, filename, data)
    g36 = excel_processor.is_g36_workbook(u.data, u.safe_filename)
    if framework == "AIRAH" and g36:
        raise ValidationFailed("This is an ASHRAE G36 point-mapping workbook. Upload it to the ASHRAE G36 matrix instead.")
    if framework == "G36" and not g36:
        raise ValidationFailed('No "Point_Mapping" sheet found. Upload the AIRAH DA28 matrix to the AIRAH matrix instead.')
    parsed = excel_processor.read_g36_status(u.data, u.safe_filename) if g36 else excel_processor.read_matrix(u.data, u.safe_filename)
    if not g36:
        from ..document_processing.matrix import totals_differences
        diffs = totals_differences(parsed, parsed.get("totals") or {})
        if diffs:
            parts = [f"{k}: declared {v['declared']}, parsed {v['actual']}" for k, v in diffs.items()]
            raise ValidationFailed("Matrix totals block does not match parsed counts (" + "; ".join(parts) + ").")
    i = intake(db, b, kind, filename, data)
    if g36:
        _, s = points_service.load_g36_workbook(db, b, parsed, i.document, i.document.original_filename, actor)
        nc = s["clauses"]
        msg = f"{s['points']} G36 points read, {s['mapped']} mapped{f', {nc} clause statuses' if nc else ''}."
        toast = "G36 workbook loaded"
    else:
        _, s = points_service.load_airah_matrix(db, b, parsed, i.document, i.document.original_filename, actor)
        msg = (f"{s['points']} points, {s['strategies']} strategies, {s['links']} links. {s['referenced']} points have a site "
               "reference." + (" Fill the Site object reference / Verified columns, or set status in the register."
                               if s["referenced"] == 0 else ""))
        toast = "Matrix loaded"
    i.document.summary = {**(i.document.summary or {}), **s}
    b.banner = None
    out = Outcome(documents=[i.document], messages=[msg], toast=toast)
    if i.duplicate:
        out.duplicates.append(i.document.id)
        out.warnings.append(_dup_warning(i))
    return out


def import_point_list(db: Session, b: Building, filename: str, data: bytes, frameworks: Sequence[str],
                      actor: Actor) -> PointImportResult:
    if filename.lower().endswith((".xlsx", ".xlsm", ".xls")):
        # A filled traceability workbook is not a plain point list: reading its legend and headings as point names gives
        # a register of junk ("Caution", "Cells to fill in") and every point stays Not mapped. Load it as the matrix.
        matrix_fw = "G36" if excel_processor.is_g36_workbook(data, filename) else \
            "AIRAH" if excel_processor.is_airah_matrix_workbook(data, filename) else None
        if matrix_fw:
            out = upload_matrix(db, b, matrix_fw, filename, data, actor)
            doc = out.documents[0]
            s = doc.summary or {}
            n = int(s.get("points") or 0)
            fw_label = "ASHRAE G36" if matrix_fw == "G36" else "AIRAH DA28"
            return PointImportResult(
                document_id=doc.id, duplicate_file=bool(out.duplicates), rows=n, created=n, skipped_duplicates=0,
                already_imported=0, name_collisions=[], matched={matrix_fw: int(s.get("mapped") or 0)},
                messages=[f"This file is the {fw_label} traceability matrix, so it was loaded as the matrix, not as a "
                          "point list.", *out.messages, *out.warnings])
    i = intake(db, b, "pointlist", filename, data)
    parsed = point_import.parse(i.upload.data, i.upload.ext, i.upload.safe_filename)
    res = points_service.import_points(db, b, i.document, parsed, i.duplicate, frameworks, actor)
    i.document.summary = {**(i.document.summary or {}), "rows": parsed.rows, "created": res.created,
                          "matched": res.matched}
    b.banner = None
    if i.duplicate:
        res.messages.insert(0, _dup_warning(i))
    return res


def download(db: Session, b: Building, document_id: uuid.UUID) -> tuple[BuildingDocument, bytes]:
    doc = DocumentRepository(db).get(b.id, document_id)
    return doc, get_storage().get(doc.storage_key)


def content_disposition(filename: str, inline: bool = False) -> str:
    from urllib.parse import quote
    ascii_name = re.sub(r'[^A-Za-z0-9._ -]+', "_", filename) or "download"
    return f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
