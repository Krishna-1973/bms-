from __future__ import annotations

import uuid

from sqlalchemy import select

from ..core.errors import NotFound
from ..models import Project
from .base import BuildingScoped


class ProjectRepository(BuildingScoped[Project]):
    model = Project
    label = "Project"

    def by_id(self, project_id: uuid.UUID) -> Project:
        """Look up a project from a top-level /projects/{id} route; the caller then checks access to its building."""
        p = self.db.get(Project, project_id)
        if p is None:
            raise NotFound("Project not found")
        return p

    def default(self, building_id: uuid.UUID) -> Project | None:
        return self.db.scalar(self.query(building_id).where(Project.is_default.is_(True)))

    def by_name(self, building_id: uuid.UUID, name: str) -> Project | None:
        return self.db.scalar(select(Project).where(Project.building_id == building_id, Project.name == name))
