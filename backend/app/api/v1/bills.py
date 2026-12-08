from __future__ import annotations

from fastapi import APIRouter, File, Response, UploadFile

from ...core.errors import ValidationFailed
from ...schemas.documents import BillsOut, BillTextIn, DocumentOut, UploadResult, Utility, UtilityBills
from ...services import building_service, document_service, profile_service
from .deps import DB, ActorDep, BuildingDep, read_upload

router = APIRouter(tags=["bills"])
MAX_BILL_FILES = 36


@router.get("/buildings/{building_id}/bills", response_model=BillsOut,
            summary="Electricity, gas and water bills with validation warnings")
def get_bills(b: BuildingDep, db: DB):
    return BillsOut(**{u: profile_service.utility_bills(db, b, u) for u in ("electricity", "gas", "water")})


@router.post("/buildings/{building_id}/bills/{utility}", response_model=UploadResult, status_code=201,
             summary="Upload bills (PDF or CSV/TXT, several at once)",
             description="Bills are merged month by month into the bill table (a later file wins a month), so 12 to 24 "
                         f"months can be loaded at once or added over time; up to {MAX_BILL_FILES} files per upload. A "
                         "single CSV on an empty table is kept as typed. The same file uploaded twice is detected by "
                         "checksum and the stored copy reused.")
async def upload_bills(utility: Utility, b: BuildingDep, db: DB, actor: ActorDep, files: list[UploadFile] = File(...)):
    from fastapi.concurrency import run_in_threadpool
    if len(files) > MAX_BILL_FILES:
        raise ValidationFailed(f"Upload at most {MAX_BILL_FILES} bill files at a time.")
    got = [await read_upload(f) for f in files]
    out = await run_in_threadpool(document_service.upload_bills, db, b, utility, got, actor)
    d = building_service.detail(db, b)
    return UploadResult(documents=[DocumentOut.model_validate(x) for x in out.documents], duplicates=out.duplicates,
                        messages=out.messages, warnings=out.warnings, toast=out.toast, profile=d.profile, state=d.state)


@router.put("/buildings/{building_id}/bills/{utility}", response_model=UtilityBills, summary="Replace the bill text",
            description="The text stays editable as in the original. Saving re-parses it into the bill rows.")
def put_bill_text(utility: Utility, body: BillTextIn, b: BuildingDep, db: DB, actor: ActorDep):
    document_service.set_bill_text(db, b, utility, body.text, actor)
    return profile_service.utility_bills(db, b, utility)


@router.delete("/buildings/{building_id}/bills/{utility}", status_code=204, summary="Clear the bills of one utility")
def delete_bills(utility: Utility, b: BuildingDep, db: DB, actor: ActorDep):
    document_service.set_bill_text(db, b, utility, "", actor)
    return Response(status_code=204)
