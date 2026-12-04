from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import update

from ..models import MatrixUpload
from .base import BuildingScoped


class MatrixRepository(BuildingScoped[MatrixUpload]):
    model = MatrixUpload
    label = "Matrix"

    def active(self, building_id: uuid.UUID, framework: str) -> MatrixUpload | None:
        return self.db.scalar(self.query(building_id).where(MatrixUpload.framework == framework,
                                                            MatrixUpload.is_active.is_(True)))

    def history(self, building_id: uuid.UUID, framework: str | None = None) -> Sequence[MatrixUpload]:
        where = [MatrixUpload.framework == framework] if framework else []
        return self.list(building_id, *where, order_by=MatrixUpload.created_at.desc())

    def activate(self, m: MatrixUpload) -> MatrixUpload:
        """Make m the only active matrix for its building and framework."""
        self.db.execute(update(MatrixUpload).where(MatrixUpload.building_id == m.building_id,
                                                   MatrixUpload.framework == m.framework)
                        .values(is_active=False))
        m.is_active = True
        self.db.add(m)
        self.db.flush()
        return m
