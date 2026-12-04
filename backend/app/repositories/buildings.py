from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select

from ..core.errors import NotFound
from ..models import Building
from .base import Repository


class BuildingRepository(Repository[Building]):
    model = Building

    def find(self, building_id: uuid.UUID) -> Building | None:
        return self.db.get(Building, building_id)

    def get(self, building_id: uuid.UUID) -> Building:
        b = self.find(building_id)
        if b is None:
            raise NotFound("Building not found")
        return b

    def list(self) -> Sequence[Building]:
        return self.db.scalars(select(Building).order_by(Building.updated_at.desc(), Building.id)).all()
