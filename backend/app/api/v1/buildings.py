from __future__ import annotations

from fastapi import APIRouter, Query, Response

from ...repositories import AuditRepository, ProjectRepository
from ...schemas.building import BuildingCreate, BuildingDetail, BuildingSummary, BuildingUpdate
from ...schemas.profile import ProfileUpdate
from ...services import building_service, document_service, profile_service
from .deps import DB, ActorDep, BuildingDep

router = APIRouter(tags=["buildings"])


@router.get("/buildings", response_model=list[BuildingSummary], summary="List buildings")
def list_buildings(db: DB):
    return building_service.summaries(db)


@router.post("/buildings", response_model=BuildingDetail, status_code=201, summary="Create a building",
             description="Creates the building with an empty profile, a default assessment project and both framework "
                         "matrices. Every point starts Not mapped.")
def create_building(body: BuildingCreate, db: DB, actor: ActorDep):
    b = building_service.create(db, body, actor)
    return building_service.detail(db, b)


@router.get("/buildings/{building_id}", response_model=BuildingDetail, summary="Building with profile, state and projects")
def get_building(b: BuildingDep, db: DB):
    return building_service.detail(db, b)


@router.put("/buildings/{building_id}", response_model=BuildingDetail, summary="Rename, change basis or notes")
def update_building(body: BuildingUpdate, b: BuildingDep, db: DB, actor: ActorDep):
    building_service.update(db, b, body, actor)
    return building_service.detail(db, b)


@router.delete("/buildings/{building_id}", status_code=204, summary="Delete a building and all its data and files")
def delete_building(b: BuildingDep, db: DB, actor: ActorDep):
    building_service.delete(db, b, actor)
    return Response(status_code=204)


@router.put("/buildings/{building_id}/profile", response_model=BuildingDetail, summary="Update site settings and texts",
            description="Site form fields sent here count as edited by the user unless mark_user is false. Bill text is "
                        "re-parsed into the bill tables and manual text into the extracted facts, in the same transaction.")
def update_profile(body: ProfileUpdate, b: BuildingDep, db: DB, actor: ActorDep):
    changes = profile_service.update(db, b, body)
    if "manual_text" in body.model_fields_set:
        p = b.profile
        document_service.apply_manual_facts(db, b, [p.manual_text or ""], None, p.manual_name or "Edited manual text")
    AuditRepository(db).record(actor, "update", "building_profile", b.id, b.id, changes)
    return building_service.detail(db, b)


@router.get("/buildings/{building_id}/audit", summary="Audit trail of a building")
def audit_log(b: BuildingDep, db: DB, limit: int = Query(100, ge=1, le=500)):
    return [{"id": str(a.id), "created_at": a.created_at, "actor": a.actor, "action": a.action,
             "entity_type": a.entity_type, "entity_id": a.entity_id, "changes": a.changes}
            for a in AuditRepository(db).for_building(b.id, limit)]


@router.post("/demo", response_model=BuildingDetail, status_code=201, tags=["demo"],
             summary="Load the demonstration building",
             description="Creates the Citadines Trafalgar Square example (manual, 12 months of bills, illustrative point "
                         "statuses), flagged is_demo and watermarked in reports. Disabled when ENABLE_DEMO=false.")
def seed_demo(db: DB, actor: ActorDep):
    from ...services import analysis_service
    b = building_service.seed_demo(db, actor)
    project = ProjectRepository(db).default(b.id)
    assert project is not None
    analysis_service.run(db, b, project, "AIRAH", actor)
    return building_service.detail(db, b)
