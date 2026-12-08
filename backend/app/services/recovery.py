"""Startup recovery for the single-process install (CELERY_EAGER): its job queues live in memory, so stopping the app
(Stop.bat, a reboot, a crash) loses whatever was queued or running, and those rows would otherwise say "running" for
ever: a document never indexed or read, a report never rendered, AI findings that never finish (and every report then
warns that enrichment is still running).

Work that is safe to repeat is queued again: embedding a document's chunks, the AI reading of a document, and the AI
findings of the latest analysis per building and framework (it clears and redoes them). An analysis or report that was
cut off is marked failed with a plain message, so the screen stops waiting and the user can run it again."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AnalysisRun, BuildingDocument, DocumentChunk, GeneratedReport

log = logging.getLogger("bvd.recovery")
INTERRUPTED = "Interrupted: the application stopped while this was running. Run it again."


def recover(db: Session) -> dict[str, int]:
    from ..workers.tasks import dispatch_background, enrich_run, extract_document, extract_equipment, index_document
    now = datetime.now(UTC)
    out = {"analyses": 0, "reports": 0, "index": 0, "extract": 0, "enrich": 0}

    for ar in db.scalars(select(AnalysisRun).where(AnalysisRun.status.in_(("queued", "running")))):
        ar.status, ar.error, ar.finished_at = "failed", INTERRUPTED, now
        out["analyses"] += 1
    for rep in db.scalars(select(GeneratedReport).where(GeneratedReport.status.in_(("queued", "rendering")))):
        rep.status, rep.error = "failed", INTERRUPTED
        out["reports"] += 1

    # AI findings: redo only the newest run of each building and framework; older interrupted ones are superseded
    stuck = list(db.scalars(select(AnalysisRun).where(AnalysisRun.status == "succeeded",
                                                      AnalysisRun.ai_status.in_(("running", "queued", "pending")))
                            .order_by(AnalysisRun.created_at.desc())))
    seen: set[tuple] = set()
    redo: list[str] = []
    recent = now - timedelta(hours=24)
    for ar in stuck:
        key = (ar.building_id, ar.framework)
        created = ar.created_at if ar.created_at.tzinfo else ar.created_at.replace(tzinfo=UTC)
        # older work is closed, not redone: one restart must not queue hours of AI work for old buildings
        if key in seen or created < recent:
            ar.ai_status = "failed"
            ar.ai_summary = {**(ar.ai_summary or {}), "errors": [INTERRUPTED]}
            continue
        seen.add(key)
        redo.append(str(ar.id))

    index: list[str] = []
    extract: list[str] = []
    equip: list[str] = []
    for doc in db.scalars(select(BuildingDocument).where(BuildingDocument.status.in_(("extracted", "indexed", "partial")))):
        unembedded = db.scalar(select(DocumentChunk.id).where(DocumentChunk.document_id == doc.id,
                                                              DocumentChunk.embedding.is_(None)).limit(1))
        ai = (doc.summary or {}).get("ai_extraction") or {}
        if unembedded is not None and doc.status != "indexed":
            index.append(str(doc.id))  # embedding queues the AI reading itself
        elif ai.get("status") in ("running", "queued"):
            # facts already read: only the equipment pass is left
            (equip if ai.get("facts_done") and ai.get("phase") == "equipment" else extract).append(str(doc.id))
    db.commit()

    for did in index:
        dispatch_background(index_document, did)
    for did in extract:
        dispatch_background(extract_document, did)
    for did in equip:
        dispatch_background(extract_equipment, did)
    for rid in redo:
        dispatch_background(enrich_run, rid)
    out.update(index=len(index), extract=len(extract) + len(equip), enrich=len(redo))
    if any(out.values()):
        log.info("recovered interrupted work", extra=out)
    return out
