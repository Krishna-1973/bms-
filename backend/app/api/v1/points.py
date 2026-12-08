from __future__ import annotations

import uuid

from fastapi import APIRouter, File, Query, Response, UploadFile
from sqlalchemy import or_

from ...models import BmsPoint
from ...repositories import BmsPointRepository
from ...schemas.common import Page, framework
from ...schemas.points import BmsPointOut, BmsPointUpdate, MappingsOut, MappingsUpdate, PointImportResult, PointRow, VerifyRequest
from ...services import document_service, points_service
from .deps import DB, ActorDep, BuildingDep, read_upload

router = APIRouter(tags=["points"])

FrameworkQuery = Query(..., description="airah or ashrae-g36 (AIRAH / G36 also accepted)")


@router.post("/buildings/{building_id}/points/import", response_model=PointImportResult, status_code=201,
             summary="Import a BMS point list (CSV, TXT, XLSX, XLSM)",
             description="Stores the site's BMS points (duplicates skipped, same name on another device flagged) and "
                         "matches them to the framework tags. A matched tag becomes Mapped, never Verified.")
async def import_points(b: BuildingDep, db: DB, actor: ActorDep, file: UploadFile = File(...),
                        frameworks: str = Query("airah,ashrae-g36", description="Comma-separated frameworks to match")):
    from fastapi.concurrency import run_in_threadpool
    name, data = await read_upload(file)
    fws = [framework(f.strip()) for f in frameworks.split(",") if f.strip()]
    return await run_in_threadpool(document_service.import_point_list, db, b, name, data, fws, actor)


@router.post("/buildings/{building_id}/points/import-defaults", status_code=201,
             summary="Import the bundled AIRAH + ASHRAE G36 default matrices",
             description="Loads the installer/Desktop default workbooks so reports are based on AIRAH + G36 without "
                         "the user choosing those files every time. A later /points/import call can override.")
def import_default_matrices(b: BuildingDep, db: DB, actor: ActorDep):
    from ...services import default_matrices
    return default_matrices.import_defaults(db, b, actor)


@router.get("/buildings/{building_id}/points", response_model=Page[BmsPointOut], summary="The site's BMS point register")
def list_points(b: BuildingDep, db: DB, q: str | None = Query(None, max_length=100),
                duplicates: bool | None = Query(None, description="Only flagged (true) or unflagged (false) points"),
                device: str | None = Query(None, max_length=120), limit: int = Query(100, ge=1, le=1000),
                offset: int = Query(0, ge=0)):
    repo = BmsPointRepository(db)
    where = []
    if q:
        like = f"%{q.lower()}%"
        where.append(or_(BmsPoint.normalised_name.like(like), BmsPoint.description.ilike(like), BmsPoint.name.ilike(like)))
    if duplicates is not None:
        where.append(BmsPoint.is_duplicate.is_(duplicates))
    if device:
        where.append(BmsPoint.device == device)
    items = repo.list(b.id, *where, order_by=(BmsPoint.name, BmsPoint.device), limit=limit, offset=offset)
    return Page[BmsPointOut](items=[BmsPointOut.model_validate(p) for p in items], total=repo.count(b.id, *where),
                             limit=limit, offset=offset)


@router.get("/buildings/{building_id}/points/{point_id}", response_model=BmsPointOut, summary="One BMS point")
def get_point(point_id: uuid.UUID, b: BuildingDep, db: DB):
    return BmsPointRepository(db).get(b.id, point_id)


@router.put("/buildings/{building_id}/points/{point_id}", response_model=BmsPointOut, summary="Edit a BMS point")
def update_point(point_id: uuid.UUID, body: BmsPointUpdate, b: BuildingDep, db: DB, actor: ActorDep):
    from ...repositories import AuditRepository
    p = BmsPointRepository(db).get(b.id, point_id)
    data = body.model_dump(exclude_unset=True)
    changes = {k: [getattr(p, k), v] for k, v in data.items() if getattr(p, k) != v}
    for k, v in data.items():
        setattr(p, k, v)
    db.flush()
    AuditRepository(db).record(actor, "update", "bms_point", p.id, b.id, changes)
    return p


@router.delete("/buildings/{building_id}/points/{point_id}", status_code=204, summary="Delete a BMS point")
def delete_point(point_id: uuid.UUID, b: BuildingDep, db: DB, actor: ActorDep):
    points_service.delete_point(db, b, point_id, actor)
    return Response(status_code=204)


@router.get("/buildings/{building_id}/mappings", response_model=MappingsOut,
            summary="Framework requirement points with their mapping status")
def get_mappings(b: BuildingDep, db: DB, framework_slug: str = Query(..., alias="framework",
                                                                     description="airah or ashrae-g36")):
    return points_service.mappings_out(db, b, framework(framework_slug))


@router.put("/buildings/{building_id}/mappings", response_model=MappingsOut, summary="Set statuses / site references",
            description="A status change marks the point as set by a person; a reference on a Not mapped point maps it. "
                        "Link a register point with bms_point_id.")
def put_mappings(body: MappingsUpdate, b: BuildingDep, db: DB, actor: ActorDep,
                 framework_slug: str = Query(..., alias="framework")):
    fw = framework(framework_slug)
    points_service.update_mappings(db, b, fw, body, actor)
    return points_service.mappings_out(db, b, fw)


@router.get("/buildings/{building_id}/mappings/missing.csv", summary="Not mapped points as CSV",
            response_class=Response, responses={200: {"content": {"text/csv": {}}}})
def missing_csv(b: BuildingDep, db: DB, framework_slug: str = Query(..., alias="framework")):
    fw = framework(framework_slug)
    return Response(points_service.missing_csv(db, b, fw), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="missing-points-{fw}.csv"'})


@router.post("/buildings/{building_id}/mappings/{mapping_id}/verify", response_model=PointRow,
             summary="Mark a point Verified (records who and when)")
def verify_mapping(mapping_id: uuid.UUID, body: VerifyRequest, b: BuildingDep, db: DB, actor: ActorDep):
    row = points_service.verify(db, b, mapping_id, body, actor)
    out = points_service.mappings_out(db, b, row.framework)
    return next(p for p in out.points if p.tag == row.tag)
