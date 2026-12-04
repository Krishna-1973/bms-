from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JSONType, UTCDateTime, UUIDPk, utcnow


class AuditLog(UUIDPk, Base):
    """Who changed what. building_id is kept without a foreign key so the trail survives a deleted building."""
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_building_created", "building_id", "created_at"),
                      Index("ix_audit_logs_entity", "entity_type", "entity_id"))

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64))
    building_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    request_id: Mapped[str | None] = mapped_column(String(64))
    changes: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
