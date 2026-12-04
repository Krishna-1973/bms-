from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import delete

from ..models import BmsPoint, PointMapping
from .base import BuildingScoped


class BmsPointRepository(BuildingScoped[BmsPoint]):
    model = BmsPoint
    label = "BMS point"

    def by_identity(self, building_id: uuid.UUID) -> dict[tuple[str, str, str], BmsPoint]:
        return {(p.normalised_name, p.device, p.object_ref): p for p in self.list(building_id)}


class MappingRepository(BuildingScoped[PointMapping]):
    model = PointMapping
    label = "Mapping"

    def for_framework(self, building_id: uuid.UUID, framework: str) -> Sequence[PointMapping]:
        return self.list(building_id, PointMapping.framework == framework, order_by=PointMapping.tag)

    def by_tag(self, building_id: uuid.UUID, framework: str) -> dict[str, PointMapping]:
        return {m.tag: m for m in self.for_framework(building_id, framework)}

    def clear(self, building_id: uuid.UUID, framework: str) -> None:
        self.db.execute(delete(PointMapping).where(PointMapping.building_id == building_id,
                                                   PointMapping.framework == framework))
        self.db.flush()
