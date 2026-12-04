from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.logging import request_id_var
from ..core.security import Actor
from ..models import AuditLog


def _plain(v: Any) -> Any:
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_plain(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


class AuditRepository:
    """Audit entries are added to the caller's session, so they commit or roll back with the change they describe."""

    def __init__(self, db: Session):
        self.db = db

    def record(self, actor: Actor, action: str, entity_type: str, entity_id: Any = None, building_id: uuid.UUID | None = None,
               changes: dict | None = None) -> AuditLog:
        row = AuditLog(actor=actor.id, action=action, entity_type=entity_type,
                       entity_id=str(entity_id) if entity_id is not None else None, building_id=building_id,
                       request_id=request_id_var.get(), changes=_plain(changes or {}))
        self.db.add(row)
        return row

    def for_building(self, building_id: uuid.UUID, limit: int = 100) -> Sequence[AuditLog]:
        return self.db.scalars(select(AuditLog).where(AuditLog.building_id == building_id)
                               .order_by(AuditLog.created_at.desc()).limit(limit)).all()
