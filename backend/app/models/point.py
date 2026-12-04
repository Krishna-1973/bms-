from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import FRAMEWORKS, Base, Timestamped, UTCDateTime, UUIDPk, in_list

MAPPING_METHODS = ("default", "manual", "matrix", "g36_workbook", "pointlist", "auto_na", "demo")
STATUS_NAMES = ("Not mapped", "Mapped", "Verified", "N/A")


class BmsPoint(UUIDPk, Timestamped, Base):
    """A point that exists in the site's BMS (from an imported point list or entered by hand)."""
    __tablename__ = "bms_points"
    __table_args__ = (
        UniqueConstraint("building_id", "normalised_name", "device", "object_ref", name="identity"),
        Index("ix_bms_points_building_name", "building_id", "normalised_name"),
    )

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    normalised_name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    device: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    object_type: Mapped[str | None] = mapped_column(String(40))
    object_instance: Mapped[str | None] = mapped_column(String(40))
    object_ref: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    units: Mapped[str | None] = mapped_column(String(40))
    direction: Mapped[str | None] = mapped_column(String(8))
    equipment: Mapped[str | None] = mapped_column(String(120))
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))


class PointMapping(UUIDPk, Timestamped, Base):
    """Status of one framework requirement point for a building: 0 not mapped, 1 mapped, 2 verified, 3 N/A.

    `user` marks a status set by a person (the engines' auto N/A leaves those alone); `auto` marks an N/A the engine set
    from the manual. A tag matched by an imported point list is only ever Mapped: verification needs a person, a filled
    matrix 'Verified' column, or a passed G36 clause test."""
    __tablename__ = "point_mappings"
    __table_args__ = (
        UniqueConstraint("building_id", "framework", "tag"),
        CheckConstraint("status IN (0, 1, 2, 3)", name="status"),
        CheckConstraint(in_list("framework", FRAMEWORKS), name="framework"),
        CheckConstraint(in_list("method", MAPPING_METHODS), name="method"),
        CheckConstraint("NOT (status = 2 AND method = 'pointlist')", name="pointlist_not_verified"),
        Index("ix_point_mappings_building_framework", "building_id", "framework"),
    )

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), nullable=False)
    framework: Mapped[str] = mapped_column(String(8), nullable=False)
    tag: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ref: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    bms_point_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("bms_points.id", ondelete="SET NULL"))
    method: Mapped[str] = mapped_column(String(16), default="default", nullable=False)
    user: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_by: Mapped[str | None] = mapped_column(String(120))
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
