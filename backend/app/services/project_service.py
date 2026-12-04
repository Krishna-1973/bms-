"""Projects (assessment engagements) and their financial assumptions."""
from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from ..core.errors import Conflict, NotFound
from ..core.security import Actor
from ..models import Building, FinancialAssumptions, Project
from ..repositories import AuditRepository, BuildingRepository, ProjectRepository
from ..schemas.project import FinancialAssumptionsIn, ProjectCreate, ProjectUpdate

DEFAULT_NAME = "Default assessment"


def create(db: Session, b: Building, body: ProjectCreate, actor: Actor, is_default: bool = False) -> Project:
    repo = ProjectRepository(db)
    if repo.by_name(b.id, body.name):
        raise Conflict(f'A project named "{body.name}" already exists for this building.')
    p = Project(building_id=b.id, name=body.name, description=body.description, start_date=body.start_date,
                end_date=body.end_date, is_default=is_default, status="active")
    p.assumptions = FinancialAssumptions(**(body.assumptions or FinancialAssumptionsIn()).model_dump())
    repo.add(p)
    AuditRepository(db).record(actor, "create", "project", p.id, b.id, {"name": p.name, "default": is_default})
    return p


def ensure_default(db: Session, b: Building, actor: Actor) -> Project:
    p = ProjectRepository(db).default(b.id)
    return p or create(db, b, ProjectCreate(name=DEFAULT_NAME), actor, is_default=True)


def resolve(db: Session, b: Building, project_id: uuid.UUID | None, actor: Actor) -> Project:
    """The project to use for a building: the given one (must belong to the building) or the default."""
    if project_id is None:
        return ensure_default(db, b, actor)
    return ProjectRepository(db).get(b.id, project_id)


def get_with_building(db: Session, project_id: uuid.UUID) -> tuple[Project, Building]:
    p = ProjectRepository(db).by_id(project_id)
    b = BuildingRepository(db).find(p.building_id)
    if b is None:  # pragma: no cover - FK guarantees the building
        raise NotFound("Project not found")
    return p, b


def update(db: Session, p: Project, body: ProjectUpdate, actor: Actor) -> Project:
    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"] != p.name and ProjectRepository(db).by_name(p.building_id, data["name"]):
        raise Conflict(f'A project named "{data["name"]}" already exists for this building.')
    changes = {k: [getattr(p, k), v] for k, v in data.items() if getattr(p, k) != v}
    for k, v in data.items():
        setattr(p, k, v)
    if p.start_date and p.end_date and p.end_date < p.start_date:
        from ..core.errors import ValidationFailed
        raise ValidationFailed("end_date is before start_date")
    db.flush()
    AuditRepository(db).record(actor, "update", "project", p.id, p.building_id, changes)
    return p


def set_assumptions(db: Session, p: Project, body: FinancialAssumptionsIn, actor: Actor) -> FinancialAssumptions:
    a = p.assumptions
    if a is None:
        a = FinancialAssumptions(project_id=p.id)
        p.assumptions = a
    new = body.model_dump()
    changes = {k: [getattr(a, k), v] for k, v in new.items() if getattr(a, k) != v}
    for k, v in new.items():
        setattr(a, k, v)
    db.flush()
    AuditRepository(db).record(actor, "update", "financial_assumptions", a.id, p.building_id, changes)
    return a
