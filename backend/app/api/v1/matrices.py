from __future__ import annotations

from fastapi import APIRouter, File, UploadFile

from ...models.base import FRAMEWORKS
from ...repositories import MatrixRepository
from ...schemas.common import framework
from ...schemas.documents import DocumentOut, UploadResult
from ...schemas.points import MatricesOut, MatrixUploadOut
from ...services import building_service, document_service, points_service, profile_service
from .deps import DB, ActorDep, BuildingDep, read_upload

router = APIRouter(tags=["matrices"])


def _result(db: DB, b, out: document_service.Outcome) -> UploadResult:
    d = building_service.detail(db, b)
    return UploadResult(documents=[DocumentOut.model_validate(x) for x in out.documents], duplicates=out.duplicates,
                        messages=out.messages, warnings=out.warnings, toast=out.toast,
                        profile=profile_service.profile_out(b.profile), state=d.state)


@router.get("/buildings/{building_id}/matrices", response_model=MatricesOut, summary="Active matrix per framework and history")
def list_matrices(b: BuildingDep, db: DB):
    active = {fw: points_service.active_matrix(db, b, fw) for fw in FRAMEWORKS}
    return MatricesOut(active={fw: MatrixUploadOut.model_validate(m) for fw, m in active.items()},
                       history=[MatrixUploadOut.model_validate(m) for m in MatrixRepository(db).history(b.id)])


@router.post("/buildings/{building_id}/matrices/airah", response_model=UploadResult, status_code=201,
             summary="Upload a filled AIRAH DA28 points-traceability matrix (.xlsx, .xlsm, .xls)")
async def upload_airah(b: BuildingDep, db: DB, actor: ActorDep, file: UploadFile = File(...)):
    from fastapi.concurrency import run_in_threadpool
    name, data = await read_upload(file)
    out = await run_in_threadpool(document_service.upload_matrix, db, b, "AIRAH", name, data, actor)
    return _result(db, b, out)


@router.post("/buildings/{building_id}/matrices/ashrae-g36", response_model=UploadResult, status_code=201,
             summary="Upload an ASHRAE G36 point-mapping workbook (Point_Mapping sheet, optional clause statuses)")
async def upload_g36(b: BuildingDep, db: DB, actor: ActorDep, file: UploadFile = File(...)):
    from fastapi.concurrency import run_in_threadpool
    name, data = await read_upload(file)
    out = await run_in_threadpool(document_service.upload_matrix, db, b, "G36", name, data, actor)
    return _result(db, b, out)


@router.post("/buildings/{building_id}/matrices/{framework_slug}/reset", response_model=MatrixUploadOut,
             summary="Back to the built-in workbook; every point Not mapped (demonstration building: sample statuses)")
def reset_matrix(framework_slug: str, b: BuildingDep, db: DB, actor: ActorDep):
    return points_service.reset(db, b, framework(framework_slug), actor)
