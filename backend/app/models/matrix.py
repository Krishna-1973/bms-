from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import FRAMEWORKS, Base, JSONType, Timestamped, UUIDPk, in_list


class MatrixUpload(UUIDPk, Timestamped, Base):
    """A points workbook for one framework. workbook=None means the built-in catalogue (AIRAH DA28 matrix or the G36
    point list); a filled AIRAH matrix replaces it, a G36 workbook adds statuses and clause test results. Exactly one
    row per building and framework is active; older uploads are kept for history."""
    __tablename__ = "matrix_uploads"
    __table_args__ = (CheckConstraint(in_list("framework", FRAMEWORKS), name="framework"),
                      Index("ix_matrix_uploads_building_framework", "building_id", "framework", "is_active"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), nullable=False)
    framework: Mapped[str] = mapped_column(String(8), nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(300), default="default", nullable=False)
    workbook: Mapped[dict | None] = mapped_column(JSONType)
    clause_status: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    summary: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
