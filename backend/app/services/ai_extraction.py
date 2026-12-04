"""AI reading of one indexed document: a kind suggestion, building profile facts and equipment. Runs in the background
after the document's chunks are embedded.

Everything the model returns must quote the excerpt it came from (checked), and the quoted text must contain the value.
Results are stored as inferred and unverified: facts in extracted_document_data (method ai:building_info), equipment in
the inventory (source ai). Nothing is written to the building profile or used by the engines until a person confirms
it; the document's kind is never changed automatically."""
from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..ai import citations, retrieval, structured
from ..ai.registry import status as ai_status
from ..ai.schemas import BuildingInfoResponse, ClassificationResponse, EquipmentResponse
from ..core.config import get_settings
from ..models import Building, BuildingDocument, DocumentChunk, EquipmentItem, ExtractedDocumentData
from ..models.document import REFERENCE_KINDS

log = logging.getLogger("bvd.ai_extraction")
PROFILE_KINDS = ("functional_description", "energy_audit", "equipment_schedule", "reference_standard", "other", "manual")
EQUIPMENT_KINDS = ("functional_description", "energy_audit", "equipment_schedule", "other", "manual", "bms_export")
INFO_QUERY = ("building address floors levels storeys occupancy floor area m2 operating hours building type BMS platform "
              "controls energy sources electricity gas HVAC system chillers boilers")
EQUIP_QUERY = "equipment schedule plant chiller boiler air handling unit AHU fan coil pump cooling tower VSD capacity kW model"
MAX_EQUIP_BATCHES = 4
YIELDED = "paused"  # the equipment pass gave the model to a waiting document and is queued to run again
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _hit(c: DocumentChunk, name: str) -> retrieval.Hit:
    return retrieval.Hit(chunk=c, score=1.0, document_name=name)


def _value_in(value: str, quotes: str) -> bool:
    nq = citations.normalise(quotes)
    if citations.normalise(value) in nq:
        return True
    nums = _NUM.findall(value)
    if nums and all(n.replace(",", "") in nq.replace(",", "") for n in nums):
        return True
    words = [w for w in re.findall(r"[a-z0-9]{3,}", citations.normalise(value))]
    return bool(words) and sum(1 for w in words if w in nq) >= max(1, (len(words) + 1) // 2)


def _num(value: str) -> float | None:
    m = _NUM.search(value or "")
    try:
        return float(m.group(0).replace(",", "")) if m else None
    except ValueError:
        return None


def classify(db: Session, b: Building, doc: BuildingDocument, hits: list[retrieval.Hit]) -> dict | None:
    rule = (doc.summary or {}).get("classification") or {}
    if doc.kind not in REFERENCE_KINDS or (doc.summary or {}).get("kind_hint") != "auto" or rule.get("confidence", 0) >= 0.75:
        return None
    allowed = citations.hit_map(hits)

    def check(r: ClassificationResponse) -> list[str]:
        _, errs = citations.resolve(r.evidence, allowed)
        return errs

    gen = structured.generate(db, "classification", ClassificationResponse,
                              {"filename": doc.original_filename,
                               "rule_guess": f"{rule.get('kind', 'other')} ({rule.get('reason', 'no rule matched')})",
                               "evidence": retrieval.format_evidence(hits)},
                              building_id=b.id, document_id=doc.id, validate=check)
    if not gen.ok or gen.data is None:
        return {"status": gen.outcome, "error": gen.error}
    d = gen.data
    return {"status": "ok", "kind": d.kind, "confidence": d.confidence, "reason": d.reason, "title": d.title,
            "model": gen.model}


# The manual is read one topic at a time. Each topic searches the whole document (every page is a candidate), keeps the
# best few excerpts that fit a small prompt, and asks for just those fields. Small prompts are what a small local model
# can answer reliably and quickly; one broad prompt over many excerpts timed out or was rejected on the 4B model.
TOPICS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Address, floors, floor area and building type",
     "building address street suburb city levels floors storeys number of floors floor area m2 net lettable area "
     "building type office tenants occupancy",
     ("address", "building_type", "floors", "occupancy", "floor_area")),
    ("Operating hours and energy sources",
     "operating hours time schedule occupied unoccupied start stop 7:00am 6:00pm weekdays weekends business hours "
     "electricity gas energy sources",
     ("operating_hours", "energy_sources")),
    ("HVAC plant, BMS platform and control systems",
     "BMS building management system Metasys Johnson Controls BACnet N2 DDC controllers chillers boilers cooling towers "
     "air handling units VAV variable speed drives control system",
     ("hvac_system_types", "bms_platform", "control_systems")),
)
_NOT_STATED = re.compile(r"^\W*(not\s+(stated|specified|given|provided|available|applicable|found|mentioned|known)|unknown|"
                         r"n/?a|none|nil|tbc|tba|unspecified|no\s+information|no\s+data)\b", re.I)


# A small model sometimes files a phrase under the wrong field (it listed "outside air", from a night-purge sentence, as
# an energy source). Fields with a closed meaning must name something of that kind.
_VOCAB = {"energy_sources": r"electric|\bgas\b|diesel|\boil\b|\blpg\b|\bsolar\b|steam|district|coal|biomass|"
                            r"chilled water|hot water|thermal|\bfuel"}
_VOCAB_NAME = {"energy_sources": "fuel or utility"}


def _progress(db: Session, doc: BuildingDocument, **fields: object) -> None:
    """Record where the reading is, so the page can show it. Committed at once: the next model call can take minutes."""
    cur = dict((doc.summary or {}).get("ai_extraction") or {})
    cur.update(fields)
    doc.summary = {**(doc.summary or {}), "ai_extraction": cur}
    db.commit()


def _accept_fact(f: object, allowed: dict, wanted: tuple[str, ...]) -> tuple[object | None, str | None]:
    """The first citation of a model fact if the fact passes every check, else (None, why not). A fact is dropped on
    its own: one bad fact must not throw away the good ones next to it."""
    field, value = getattr(f, "field"), str(getattr(f, "value"))  # noqa: B009
    if field not in wanted:
        return None, f"{field}: not asked for in this topic"
    if _NOT_STATED.match(value):
        return None, f"{field}: no value stated"
    if field in _VOCAB and not re.search(_VOCAB[field], value, re.I):
        return None, f"{field}: '{value[:60]}' is not a {_VOCAB_NAME[field]}"
    resolved, errs = citations.resolve(getattr(f, "evidence"), allowed)  # noqa: B009
    if not resolved:
        return None, f"{field}: " + ("; ".join(errs)[:160] or "no valid citation")
    if not _value_in(value, " ".join(c.quote for c in resolved)):
        return None, f"{field}: the quote does not contain '{value[:60]}'"
    return resolved[0], None


def building_info(db: Session, b: Building, doc: BuildingDocument) -> tuple[int, str | None]:
    """Read the building facts topic by topic. Returns (facts stored, error). Facts are stored unverified, each with the
    page and the exact quote it came from."""
    ctx = get_settings().ollama_num_ctx
    accepted: dict[str, tuple[Any, Any]] = {}
    dropped: list[str] = []
    errors: list[str] = []
    for i, (topic, query, wanted) in enumerate(TOPICS, 1):
        _progress(db, doc, status="running", phase="facts", step=topic, done=i - 1, total=len(TOPICS))
        hits = retrieval.budget(retrieval.search(db, building_id=b.id, query=query, document_ids=[doc.id], use_vectors=True,
                                                 k=8), ctx // 4)
        if not hits:
            continue
        allowed = citations.hit_map(hits)
        gen = structured.generate(db, "building_info", BuildingInfoResponse,
                                  {"building_name": b.name, "topic": topic, "fields": ", ".join(wanted),
                                   "evidence": retrieval.format_evidence(hits, max_chars=1800)},
                                  building_id=b.id, document_id=doc.id, meta={"topic": topic})
        db.commit()
        if not gen.ok or gen.data is None:
            errors.append(f"{topic}: {gen.error or gen.outcome}")
            continue
        for f in gen.data.facts:
            cite, why = _accept_fact(f, allowed, wanted)
            if cite is None:
                dropped.append(why or "rejected")
            elif f.field not in accepted:
                accepted[f.field] = (f, cite)
    db.execute(delete(ExtractedDocumentData).where(ExtractedDocumentData.document_id == doc.id,
                                                   ExtractedDocumentData.method == "ai:building_info",
                                                   ExtractedDocumentData.verification_status == "unverified"))
    for field, (f, c) in accepted.items():
        numeric = _num(f.value) if field in ("floors", "floor_area") else None
        db.add(ExtractedDocumentData(building_id=b.id, document_id=doc.id, source_name=doc.original_filename[:300],
                                     field=field, category="profile", value=f.value[:2000],
                                     numeric_value=numeric, unit=(f.unit or None) and f.unit[:30],
                                     page=c.page, quote=c.quote,
                                     method="ai:building_info", confidence="inferred", verification_status="unverified"))
    db.flush()
    _progress(db, doc, facts_done=True, dropped=[d[:200] for d in dropped[:12]], facts_found=len(accepted))
    return len(accepted), ("; ".join(errors)[:600] if errors and not accepted else None)


def equipment(db: Session, b: Building, doc: BuildingDocument) -> tuple[int, list[str]]:
    chunks = list(db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id,
                                                         DocumentChunk.building_id == b.id).order_by(DocumentChunk.ordinal)))
    if not chunks:
        return 0, []
    if doc.kind == "equipment_schedule" or len(chunks) <= 6:
        ordered = chunks
    else:
        ranked = retrieval.search(db, building_id=b.id, query=EQUIP_QUERY, document_ids=[doc.id], k=24)
        ordered = [h.chunk for h in ranked]
    budget = get_settings().ollama_num_ctx // 2
    batches: list[list[retrieval.Hit]] = []
    cur: list[retrieval.Hit] = []
    used = 0
    for c in ordered:
        if cur and used + c.token_estimate > budget:
            batches.append(cur)
            cur, used = [], 0
        cur.append(_hit(c, doc.original_filename))
        used += c.token_estimate
    if cur:
        batches.append(cur)
    db.execute(delete(EquipmentItem).where(EquipmentItem.document_id == doc.id, EquipmentItem.source == "ai",
                                           EquipmentItem.verification_status == "unverified"))
    existing = {(e.equipment_code or e.name).strip().lower()
                for e in db.scalars(select(EquipmentItem).where(EquipmentItem.building_id == b.id))}
    db.commit()
    added, errors = 0, []
    from ..workers.tasks import ai_job_waiting
    for n, hits in enumerate(batches[:MAX_EQUIP_BATCHES]):
        if ai_job_waiting(1):
            # The equipment list is optional (the manual's tagged units are already counted without the model). Another
            # document is waiting to be read: give it the model now instead of holding it for several more minutes.
            errors.append(f"{YIELDED} after {n} of {min(len(batches), MAX_EQUIP_BATCHES)} parts: another document was waiting")
            break
        allowed = citations.hit_map(hits)

        gen = structured.generate(db, "equipment", EquipmentResponse,
                                  {"building_name": b.name, "known": ", ".join(sorted(existing)[:60]) or "none",
                                   "evidence": retrieval.format_evidence(hits, max_chars=1800)},
                                  building_id=b.id, document_id=doc.id)
        if not gen.ok or gen.data is None:
            errors.append(gen.error or gen.outcome)
            if gen.outcome in ("unavailable", "error"):
                break
            continue
        for e in gen.data.equipment:
            # An item is dropped on its own when its quote is not in the excerpt or does not name it.
            resolved, _ = citations.resolve(e.evidence, allowed)
            q = " ".join(c.quote for c in resolved)
            if not resolved or not (_value_in(e.equipment_code, q) if e.equipment_code else _value_in(e.name, q)):
                continue
            key = (e.equipment_code or e.name).strip().lower()
            if key in existing:
                continue
            existing.add(key)
            cite = resolved[0]
            capacity = e.capacity if e.capacity is not None and _value_in(f"{e.capacity:g}", q) else None
            db.add(EquipmentItem(building_id=b.id, equipment_type=e.equipment_type[:60], name=e.name[:200], quantity=None,
                                 capacity=capacity,
                                 capacity_unit=(capacity is not None and e.capacity_unit or None) and e.capacity_unit[:20],
                                 source="ai", document_id=doc.id, page=cite.page, sheet=cite.sheet, quote=cite.quote,
                                 confidence="inferred", verification_status="unverified",
                                 equipment_code=(e.equipment_code or None) and e.equipment_code[:60],
                                 location=(e.location or None) and e.location[:200],
                                 manufacturer=(e.manufacturer or None) and e.manufacturer[:120]))
            added += 1
        db.commit()
    return added, errors


def run_for_document(db: Session, document_id: uuid.UUID) -> dict | None:
    doc = db.get(BuildingDocument, document_id)
    if doc is None or not get_settings().ai_enabled or doc.status in ("failed", "uploaded", "processing"):
        return None
    st = ai_status()
    at = datetime.now(UTC).isoformat()
    if not st.chat_available:
        # facts_done: a page waiting for the reading must not wait for a model that is not there
        _progress(db, doc, at=at, status="unavailable", reason=st.reason, facts_done=True, errors=[])
        return dict((doc.summary or {}).get("ai_extraction") or {})
    b = db.get(Building, doc.building_id)
    assert b is not None
    first = list(db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.ordinal)
                            .limit(4)))
    if not first:
        _progress(db, doc, at=at, status="skipped", reason="no text was read from the document", facts_done=True, errors=[])
        return dict((doc.summary or {}).get("ai_extraction") or {})
    _progress(db, doc, at=at, status="running", phase="starting", facts_done=False, errors=[], dropped=[], model=st.chat_model)
    errors: list[str] = []
    result: dict = {}
    try:
        cls = classify(db, b, doc, [_hit(c, doc.original_filename) for c in first])
        if cls:
            result["classification"] = cls
            if cls.get("status") == "ok" and cls["kind"] != doc.kind and cls["confidence"] >= 0.6:
                doc.status = "requires_review"
        # Each step ends its write before the next model call (a background task; SQLite allows one writer).
        db.commit()
        kind = doc.kind if doc.kind != "other" else ((doc.summary or {}).get("applied_as") or "other")
        if kind in PROFILE_KINDS:
            result["facts"], err = building_info(db, b, doc)
            if err:
                errors.append(f"building info: {err}")
            db.commit()
        _progress(db, doc, facts_done=True)
        if kind in EQUIPMENT_KINDS:
            if _equipment_pass(db, b, doc, result, errors):
                return dict((doc.summary or {}).get("ai_extraction") or {})
    except Exception as e:  # noqa: BLE001 - recorded on the document; the stored document and its chunks are unaffected
        log.exception("ai extraction failed", extra={"document": str(doc.id)})
        errors.append(f"{type(e).__name__}: {e}")
    _progress(db, doc, **result, facts_done=True, status="partial" if errors else "done", phase="finished",
              errors=[x[:300] for x in errors], model=st.chat_model)
    return dict((doc.summary or {}).get("ai_extraction") or {})


def _equipment_pass(db: Session, b: Building, doc: BuildingDocument, result: dict, errors: list[str]) -> bool:
    """Read the equipment. True when it paused for a waiting document: it is then queued again (only this pass, the
    facts are kept) instead of being dropped, which left a manual uploaded before the points list with no equipment."""
    _progress(db, doc, status="running", phase="equipment", step="Equipment in the manual")
    result["equipment"], errs = equipment(db, b, doc)
    if any(e.startswith(YIELDED) for e in errs):
        _progress(db, doc, **result, facts_done=True, status="queued", phase="equipment",
                  step="Equipment in the manual (after the next document)", errors=[x[:300] for x in errors])
        from ..workers.tasks import dispatch_background, extract_equipment
        db.commit()  # _progress committed the state; queue only after that, so the task reads it
        dispatch_background(extract_equipment, str(doc.id))
        return True
    errors += [f"equipment: {e}" for e in errs]
    return False


def resume_equipment(db: Session, document_id: uuid.UUID) -> dict | None:
    """The equipment pass of a document whose facts are already read (queued again after it paused)."""
    doc = db.get(BuildingDocument, document_id)
    if doc is None or not get_settings().ai_enabled or doc.status in ("failed", "uploaded", "processing"):
        return None
    b = db.get(Building, doc.building_id)
    assert b is not None
    prev = dict((doc.summary or {}).get("ai_extraction") or {})
    errors: list[str] = [e for e in prev.get("errors") or [] if not e.startswith("equipment:")]
    result: dict = {}
    try:
        if _equipment_pass(db, b, doc, result, errors):
            return dict((doc.summary or {}).get("ai_extraction") or {})
    except Exception as e:  # noqa: BLE001
        log.exception("ai equipment failed", extra={"document": str(doc.id)})
        errors.append(f"{type(e).__name__}: {e}")
    _progress(db, doc, **result, facts_done=True, status="partial" if errors else "done", phase="finished",
              errors=[x[:300] for x in errors])
    return dict((doc.summary or {}).get("ai_extraction") or {})
