from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..core.database import on_commit
from ..core.errors import Forbidden
from ..core.security import Actor
from ..engines import reference as ref
from ..models import AnalysisResult, AnalysisRun, Building, Project
from ..models.base import FRAMEWORKS
from ..repositories import AuditRepository, BuildingRepository, ProjectRepository
from ..schemas.building import BuildingCreate, BuildingDetail, BuildingOut, BuildingSummary, BuildingUpdate, LatestRun
from ..schemas.project import ProjectOut
from . import document_service, points_service, profile_service, project_service
from .storage import delete_building

DEMO_LABEL = "Demonstration data — the Citadines Trafalgar Square example from the original tool. Point statuses are " \
             "illustrative, not a site survey."


def create(db: Session, body: BuildingCreate, actor: Actor, is_demo: bool = False) -> Building:
    b = Building(name=body.name, basis=body.basis, notes=body.notes, is_demo=is_demo)
    b.profile = profile_service.new_profile(body.name)
    db.add(b)
    db.flush()
    for fw in FRAMEWORKS:
        points_service.init_framework(db, b, fw)
    project_service.ensure_default(db, b, actor)
    AuditRepository(db).record(actor, "create", "building", b.id, b.id, {"name": b.name, "basis": b.basis, "demo": is_demo})
    return b


def update(db: Session, b: Building, body: BuildingUpdate, actor: Actor) -> Building:
    data = body.model_dump(exclude_unset=True)
    changes = {k: [getattr(b, k), v] for k, v in data.items() if getattr(b, k) != v}
    for k, v in data.items():
        setattr(b, k, v)
    if "name" in data and b.profile is not None:
        b.profile.site_name = b.name
        b.profile.user_fields = sorted(set(b.profile.user_fields or []) | {"name"})
    db.flush()
    AuditRepository(db).record(actor, "update", "building", b.id, b.id, changes)
    return b


def delete(db: Session, b: Building, actor: Actor) -> None:
    bid = b.id
    AuditRepository(db).record(actor, "delete", "building", bid, bid, {"name": b.name})
    BuildingRepository(db).delete(b)
    on_commit(db, lambda: delete_building(bid))


def _latest(db: Session, b: Building) -> dict[str, LatestRun]:
    out: dict[str, LatestRun] = {}
    for fw in FRAMEWORKS:
        row = db.execute(select(AnalysisRun.id, AnalysisRun.created_at, AnalysisResult.overall)
                         .join(AnalysisResult, AnalysisResult.run_id == AnalysisRun.id, isouter=True)
                         .where(AnalysisRun.building_id == b.id, AnalysisRun.framework == fw,
                                AnalysisRun.status == "succeeded")
                         .order_by(AnalysisRun.created_at.desc()).limit(1)).first()
        if row:
            out[fw] = LatestRun(id=row[0], created_at=row[1], overall=row[2])
    return out


def summary(db: Session, b: Building) -> BuildingSummary:
    d = ProjectRepository(db).default(b.id)
    return BuildingSummary(**BuildingOut.model_validate(b).model_dump(), default_project_id=d.id if d else None,
                           latest=_latest(db, b))


def summaries(db: Session) -> list[BuildingSummary]:
    return [summary(db, b) for b in BuildingRepository(db).list()]


def detail(db: Session, b: Building) -> BuildingDetail:
    projects = ProjectRepository(db).list(b.id, order_by=(Project.is_default.desc(), Project.created_at))
    default = next((p for p in projects if p.is_default), projects[0] if projects else None)
    no_capex = bool(default.assumptions.no_capex) if default and default.assumptions else True
    return BuildingDetail(**summary(db, b).model_dump(), profile=profile_service.profile_out(b.profile),
                          state=profile_service.state(b.profile, no_capex),
                          projects=[ProjectOut.model_validate(p) for p in projects])


def seed_demo(db: Session, actor: Actor) -> Building:
    """The Citadines Trafalgar Square example the original app loaded on start, flagged as demonstration data."""
    if not get_settings().enable_demo:
        raise Forbidden("The demonstration building is disabled on this server (ENABLE_DEMO=false).")
    s = ref.sample_site()
    site = s["site"]
    b = create(db, BuildingCreate(name=site["name"], basis="AIRAH"), actor, is_demo=True)
    p = b.profile
    for k in ("currency", "area", "hours", "bench", "hvac", "dem", "rate", "gas_heat", "gas_rate", "tower_w", "wat_rate"):
        setattr(p, k, site.get(k))
    p.nabers_on, p.nabers_type, p.nabers_ref = site["nabers_on"], site["nabers_type"], site["nabers_ref"]
    p.manual_text, p.manual_name, p.bill_text = s["manual"], s.get("manual_name") or "", s["bills_csv"]
    p.user_fields = []
    profile_service.refill(p)
    b.name = p.site_name or b.name
    b.banner = f"{DEMO_LABEL} {s['banner']}"
    profile_service.sync_bills(db, b)
    document_service.apply_manual_facts(db, b, [p.manual_text], None, p.manual_name or "Sample manual")
    AuditRepository(db).record(actor, "seed_demo", "building", b.id, b.id, {"name": b.name})
    return b
