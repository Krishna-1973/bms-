from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select

from ..core.errors import NotFound
from ..models import GeneratedReport
from .base import BuildingScoped


class ReportRepository(BuildingScoped[GeneratedReport]):
    model = GeneratedReport
    label = "Report"

    def by_id(self, report_id: uuid.UUID) -> GeneratedReport:
        r = self.db.get(GeneratedReport, report_id)
        if r is None:
            raise NotFound("Report not found")
        return r

    def next_version(self, project_id: uuid.UUID, framework: str, kind: str) -> int:
        q = select(func.max(GeneratedReport.version)).where(GeneratedReport.project_id == project_id,
                                                            GeneratedReport.framework == framework,
                                                            GeneratedReport.kind == kind)
        return int(self.db.scalar(q) or 0) + 1

    def for_project(self, building_id: uuid.UUID, project_id: uuid.UUID | None = None) -> Sequence[GeneratedReport]:
        where = [GeneratedReport.project_id == project_id] if project_id else []
        return self.list(building_id, *where, order_by=(GeneratedReport.created_at.desc(), GeneratedReport.version.desc()))
