from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Query, Response, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select

from ...models import BuildingDocument, EquipmentItem, ExtractedDocumentData
from ...models.base import utcnow
from ...repositories import AuditRepository, DocumentRepository, EquipmentRepository, ExtractedDataRepository
from ...schemas.documents import (
    DocumentOut,
    EquipmentIn,
    EquipmentLinksIn,
    EquipmentOut,
    EquipmentUpdate,
    ExtractedDataOut,
    ExtractedDataUpdate,
    ManualOut,
    UploadResult,
)
from ...services import building_service, document_service
from .deps import DB, ActorDep, BuildingDep, read_upload

router = APIRouter(tags=["manuals"])


@router.post("/manuals/site-preview", summary="Read the site settings a manual states (nothing is saved)",
             description="Used by the upload form to fill the building name, annual kWh, energy rate and floor area as soon "
                         "as a manual is chosen. Each value carries the page and quote it was read from; a setting the "
                         "manual does not state is listed under 'missing'.")
async def site_preview(file: UploadFile = File(...)):
    from fastapi.concurrency import run_in_threadpool
    name, data = await read_upload(file)
    return await run_in_threadpool(document_service.site_preview, name, data)


@router.post("/buildings/{building_id}/manuals", response_model=UploadResult, status_code=201,
             summary="Upload the building manual (PDF or TXT)",
             description="Fills the site fields the user has not edited and records each fact read with its page, "
                         "pattern and confidence (stated / derived / inferred). Facts start unverified.")
async def upload_manual(b: BuildingDep, db: DB, actor: ActorDep, file: UploadFile = File(...),
                        async_: bool = Query(False, alias="async", description="Read the manual in the background (202)")):
    from fastapi.concurrency import run_in_threadpool
    name, data = await read_upload(file)
    if async_:
        from ...core.database import on_commit
        from ...workers.tasks import dispatch, process_document
        doc = document_service.queue_manual(db, b, name, data)
        on_commit(db, lambda: dispatch(process_document, str(doc.id), actor.id))
        return JSONResponse(status_code=202, content={
            "document_id": str(doc.id), "status": doc.status,
            "status_url": f"/api/v1/buildings/{b.id}/documents/{doc.id}"})
    out = await run_in_threadpool(document_service.upload_manual, db, b, name, data, actor)
    d = building_service.detail(db, b)
    return UploadResult(documents=[DocumentOut.model_validate(x) for x in out.documents], duplicates=out.duplicates,
                        messages=out.messages, warnings=out.warnings, toast=out.toast, profile=d.profile, state=d.state)


@router.get("/buildings/{building_id}/manuals", response_model=ManualOut, summary="The current manual")
def get_manual(b: BuildingDep, db: DB):
    p = b.profile
    doc = DocumentRepository(db).find(b.id, p.manual_document_id) if p.manual_document_id else None
    return ManualOut(document=DocumentOut.model_validate(doc) if doc else None, manual_name=p.manual_name or "",
                     facts=ExtractedDataRepository(db).count(b.id), equipment=EquipmentRepository(db).count(b.id))


@router.get("/buildings/{building_id}/extracted-data", response_model=list[ExtractedDataOut],
            summary="Facts read from the manual, with provenance")
def list_extracted(b: BuildingDep, db: DB, category: str | None = Query(None, max_length=30),
                   status: str | None = Query(None, pattern="^(unverified|confirmed|rejected)$")):
    rows = ExtractedDataRepository(db).for_building(b.id)
    return [r for r in rows if (not category or r.category == category) and (not status or r.verification_status == status)]


@router.put("/buildings/{building_id}/extracted-data/{item_id}", response_model=ExtractedDataOut,
            summary="Confirm or reject an extracted fact")
def review_extracted(item_id: uuid.UUID, body: ExtractedDataUpdate, b: BuildingDep, db: DB, actor: ActorDep):
    row: ExtractedDocumentData = ExtractedDataRepository(db).get(b.id, item_id)
    old = row.verification_status
    row.verification_status = body.verification_status
    reviewed = body.verification_status != "unverified"
    row.verified_by = actor.id if reviewed else None
    row.verified_at = utcnow() if reviewed else None
    db.flush()
    AuditRepository(db).record(actor, "review", "extracted_data", row.id, b.id,
                               {"field": row.field, "value": row.value, "status": [old, row.verification_status]})
    return row


@router.post("/buildings/{building_id}/extracted-data/{item_id}/apply", summary="Write a confirmed fact into the profile",
             description="Only confirmed facts can be applied. Floor area and weekly operating hours are engine inputs: "
                         "applying them marks the field as entered by the user and makes earlier runs stale.")
def apply_extracted(item_id: uuid.UUID, b: BuildingDep, db: DB, actor: ActorDep):
    from ...core.errors import Conflict, ValidationFailed
    from ...services import profile_service
    row: ExtractedDocumentData = ExtractedDataRepository(db).get(b.id, item_id)
    if row.verification_status != "confirmed":
        raise Conflict("Confirm the fact before applying it to the profile.", code="fact_unconfirmed")
    if row.field not in profile_service.FACT_FIELDS:
        raise ValidationFailed(f"'{row.field}' is not a profile field that can be applied.")
    try:
        upd = profile_service.fact_update(row.field, row.value, row.numeric_value, row.unit)
    except ValueError as e:
        raise ValidationFailed(str(e)) from None
    changes = profile_service.update(db, b, upd)
    AuditRepository(db).record(actor, "apply", "extracted_data", row.id, b.id, {"field": row.field, "changes": changes})
    return JSONResponse({"applied": row.field, "changes": changes,
                         "profile": profile_service.profile_out(b.profile).model_dump(mode="json")})


@router.put("/buildings/{building_id}/equipment/{item_id}/links", response_model=EquipmentOut,
            summary="Link equipment to register points and strategies")
def link_equipment(item_id: uuid.UUID, body: EquipmentLinksIn, b: BuildingDep, db: DB, actor: ActorDep):
    from ...core.errors import ValidationFailed
    from ...models import EquipmentPointLink, EquipmentStrategyLink, PointMapping
    e = EquipmentRepository(db).get(b.id, item_id)
    bad = [n for n in body.strategies if not 1 <= n <= 20]
    if bad:
        raise ValidationFailed(f"Strategies are numbered 1-20: {bad}")
    tags = sorted({t.strip()[:80] for t in body.tags if t.strip()})
    known = set(db.scalars(select(PointMapping.tag).where(PointMapping.building_id == b.id, PointMapping.tag.in_(tags))))
    unknown = [t for t in tags if t not in known]
    if unknown:
        raise ValidationFailed(f"Not in this building's point register: {', '.join(unknown[:10])}")
    for link in list(e.point_links):
        db.delete(link)
    for slink in list(e.strategy_links):
        db.delete(slink)
    db.flush()
    for t in tags:
        db.add(EquipmentPointLink(building_id=b.id, equipment_id=e.id, tag=t, source="user"))
    for n in sorted(set(body.strategies)):
        db.add(EquipmentStrategyLink(building_id=b.id, equipment_id=e.id, strategy_n=n, source="user"))
    db.flush()
    db.refresh(e)
    AuditRepository(db).record(actor, "link", "equipment", e.id, b.id, {"tags": tags, "strategies": sorted(set(body.strategies))})
    return e


@router.get("/buildings/{building_id}/equipment", response_model=list[EquipmentOut], summary="Equipment inventory")
def list_equipment(b: BuildingDep, db: DB):
    return EquipmentRepository(db).list(b.id, order_by=(EquipmentItem.equipment_type, EquipmentItem.name))


@router.post("/buildings/{building_id}/equipment", response_model=EquipmentOut, status_code=201, summary="Add equipment")
def add_equipment(body: EquipmentIn, b: BuildingDep, db: DB, actor: ActorDep):
    e = EquipmentRepository(db).add(EquipmentItem(building_id=b.id, source="user", confidence="stated", **body.model_dump()))
    AuditRepository(db).record(actor, "create", "equipment", e.id, b.id, body.model_dump())
    return e


@router.get("/buildings/{building_id}/equipment/{item_id}", response_model=EquipmentOut, summary="One equipment item")
def get_equipment(item_id: uuid.UUID, b: BuildingDep, db: DB):
    return EquipmentRepository(db).get(b.id, item_id)


@router.put("/buildings/{building_id}/equipment/{item_id}", response_model=EquipmentOut, summary="Edit equipment")
def update_equipment(item_id: uuid.UUID, body: EquipmentUpdate, b: BuildingDep, db: DB, actor: ActorDep):
    e = EquipmentRepository(db).get(b.id, item_id)
    data = body.model_dump(exclude_unset=True)
    changes = {k: [getattr(e, k), v] for k, v in data.items() if getattr(e, k) != v}
    for k, v in data.items():
        setattr(e, k, v)
    db.flush()
    AuditRepository(db).record(actor, "update", "equipment", e.id, b.id, changes)
    return e


@router.delete("/buildings/{building_id}/equipment/{item_id}", status_code=204, summary="Delete equipment")
def delete_equipment(item_id: uuid.UUID, b: BuildingDep, db: DB, actor: ActorDep):
    repo = EquipmentRepository(db)
    e = repo.get(b.id, item_id)
    AuditRepository(db).record(actor, "delete", "equipment", e.id, b.id, {"name": e.name})
    repo.delete(e)
    return Response(status_code=204)


@router.get("/buildings/{building_id}/documents", response_model=list[DocumentOut], summary="Uploaded documents")
def list_documents(b: BuildingDep, db: DB, kind: str | None = Query(None, max_length=20)):
    where = [BuildingDocument.kind == kind] if kind else []
    return DocumentRepository(db).list(b.id, *where, order_by=BuildingDocument.created_at.desc())


@router.get("/buildings/{building_id}/documents/{document_id}", response_model=DocumentOut,
            summary="One uploaded document (status: processing, processed or failed)")
def get_document(document_id: uuid.UUID, b: BuildingDep, db: DB):
    return DocumentRepository(db).get(b.id, document_id)


@router.get("/buildings/{building_id}/documents/{document_id}/download", summary="Download an uploaded document",
            response_class=Response)
def download_document(document_id: uuid.UUID, b: BuildingDep, db: DB):
    doc, data = document_service.download(db, b, document_id)
    return Response(data, media_type=doc.content_type,
                    headers={"Content-Disposition": document_service.content_disposition(doc.original_filename),
                             "X-Content-Type-Options": "nosniff"})
