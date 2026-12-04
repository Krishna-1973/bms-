from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select

from ..core.errors import NotFound
from ..models import AnalysisRun, IdentifiedGap, SavingsOpportunity
from .base import BuildingScoped


class AnalysisRepository(BuildingScoped[AnalysisRun]):
    model = AnalysisRun
    label = "Analysis run"

    def by_id(self, run_id: uuid.UUID) -> AnalysisRun:
        r = self.db.get(AnalysisRun, run_id)
        if r is None:
            raise NotFound("Analysis run not found")
        return r

    def latest(self, building_id: uuid.UUID, project_id: uuid.UUID | None = None, framework: str | None = None,
               status: str | None = "succeeded") -> AnalysisRun | None:
        q = self.query(building_id)
        if project_id:
            q = q.where(AnalysisRun.project_id == project_id)
        if framework:
            q = q.where(AnalysisRun.framework == framework)
        if status:
            q = q.where(AnalysisRun.status == status)
        return self.db.scalar(q.order_by(AnalysisRun.created_at.desc(), AnalysisRun.id.desc()).limit(1))

    def history(self, building_id: uuid.UUID, project_id: uuid.UUID | None = None, framework: str | None = None,
                limit: int = 50) -> Sequence[AnalysisRun]:
        where = []
        if project_id:
            where.append(AnalysisRun.project_id == project_id)
        if framework:
            where.append(AnalysisRun.framework == framework)
        return self.list(building_id, *where, order_by=(AnalysisRun.created_at.desc(), AnalysisRun.id.desc()), limit=limit)

    def gaps(self, run_id: uuid.UUID) -> Sequence[IdentifiedGap]:
        return self.db.scalars(select(IdentifiedGap).where(IdentifiedGap.run_id == run_id).order_by(IdentifiedGap.seq)).all()

    def opportunities(self, run_id: uuid.UUID) -> Sequence[SavingsOpportunity]:
        return self.db.scalars(select(SavingsOpportunity).where(SavingsOpportunity.run_id == run_id)
                               .order_by(SavingsOpportunity.strategy_n)).all()
