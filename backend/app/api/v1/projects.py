from __future__ import annotations

import uuid

from fastapi import APIRouter

from ...core.security import require_building_access
from ...models import Project
from ...repositories import ProjectRepository
from ...schemas.project import FinancialAssumptionsIn, FinancialAssumptionsOut, ProjectCreate, ProjectOut, ProjectUpdate
from ...services import project_service
from .deps import DB, ActorDep, BuildingDep

router = APIRouter(tags=["projects"])


@router.get("/buildings/{building_id}/projects", response_model=list[ProjectOut], summary="Assessment projects of a building")
def list_projects(b: BuildingDep, db: DB):
    return ProjectRepository(db).list(b.id, order_by=(Project.is_default.desc(), Project.created_at))


@router.post("/buildings/{building_id}/projects", response_model=ProjectOut, status_code=201, summary="Create a project")
def create_project(body: ProjectCreate, b: BuildingDep, db: DB, actor: ActorDep):
    return project_service.create(db, b, body, actor)


def _project(db: DB, actor: ActorDep, project_id: uuid.UUID) -> Project:
    p, b = project_service.get_with_building(db, project_id)
    require_building_access(actor, b.id)
    return p


@router.get("/projects/{project_id}", response_model=ProjectOut, summary="A project with its financial assumptions")
def get_project(project_id: uuid.UUID, db: DB, actor: ActorDep):
    return _project(db, actor, project_id)


@router.put("/projects/{project_id}", response_model=ProjectOut, summary="Update a project")
def update_project(project_id: uuid.UUID, body: ProjectUpdate, db: DB, actor: ActorDep):
    return project_service.update(db, _project(db, actor, project_id), body, actor)


@router.put("/projects/{project_id}/financial-assumptions", response_model=FinancialAssumptionsOut,
            summary="Set the financial assumptions of a project")
def set_assumptions(project_id: uuid.UUID, body: FinancialAssumptionsIn, db: DB, actor: ActorDep):
    return project_service.set_assumptions(db, _project(db, actor, project_id), body, actor)
