"""Data access. Every query on building data is scoped by building_id, so an id from another building behaves exactly
like an id that does not exist (404, nothing revealed)."""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from ..core.errors import NotFound

T = TypeVar("T")


class Repository(Generic[T]):
    model: type[T]
    label = "Resource"

    def __init__(self, db: Session):
        self.db = db

    def add(self, obj: T) -> T:
        self.db.add(obj)
        self.db.flush()
        return obj

    def delete(self, obj: T) -> None:
        self.db.delete(obj)
        self.db.flush()


class BuildingScoped(Repository[T]):
    """Repository for a table with a building_id column."""

    def query(self, building_id: uuid.UUID) -> Select[tuple[T]]:
        return select(self.model).where(self.model.building_id == building_id)  # type: ignore[attr-defined]

    def find(self, building_id: uuid.UUID, obj_id: uuid.UUID) -> T | None:
        return self.db.scalar(self.query(building_id).where(self.model.id == obj_id))  # type: ignore[attr-defined]

    def get(self, building_id: uuid.UUID, obj_id: uuid.UUID) -> T:
        obj = self.find(building_id, obj_id)
        if obj is None:
            raise NotFound(f"{self.label} not found")
        return obj

    def list(self, building_id: uuid.UUID, *where: Any, order_by: Any = None, limit: int | None = None,
             offset: int = 0) -> Sequence[T]:
        q = self.query(building_id).where(*where)
        if order_by is not None:
            q = q.order_by(*(order_by if isinstance(order_by, (list, tuple)) else (order_by,)))
        if limit is not None:
            q = q.limit(limit)
        if offset:
            q = q.offset(offset)
        return self.db.scalars(q).all()

    def count(self, building_id: uuid.UUID, *where: Any) -> int:
        q = select(func.count()).select_from(self.model).where(self.model.building_id == building_id, *where)  # type: ignore[attr-defined]
        return int(self.db.scalar(q) or 0)
