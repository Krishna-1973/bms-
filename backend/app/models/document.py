from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Float, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, JSONType, Timestamped, UTCDateTime, UUIDPk, in_list

if TYPE_CHECKING:
    from .building import Building

# the first seven change the analysis inputs when applied; the rest are reference documents read for evidence only
INPUT_KINDS = ("electricity_bill", "gas_bill", "water_bill", "manual", "matrix_airah", "matrix_g36", "pointlist")
REFERENCE_KINDS = ("functional_description", "reference_standard", "energy_audit", "equipment_schedule", "bms_export",
                   "trend_log", "other")
DOCUMENT_KINDS = INPUT_KINDS + REFERENCE_KINDS
# uploaded: stored, not read yet; extracted: text and tables read and chunked (keyword search only); indexed: chunks
# also embedded; partial: some pages unreadable (e.g. scanned pages without OCR) or some chunks not embedded;
# requires_review: no usable text, or the kind could not be determined with confidence
DOCUMENT_STATUSES = ("uploaded", "processing", "extracted", "indexed", "partial", "failed", "requires_review")
CONFIDENCE = ("stated", "derived", "inferred")
VERIFICATION = ("unverified", "confirmed", "rejected")


class BuildingDocument(UUIDPk, Timestamped, Base):
    """An uploaded file. The bytes live in object storage under storage_key; the path is never exposed."""
    __tablename__ = "building_documents"
    __table_args__ = (UniqueConstraint("building_id", "sha256"),
                      CheckConstraint(in_list("kind", DOCUMENT_KINDS), name="kind"),
                      CheckConstraint(in_list("status", DOCUMENT_STATUSES), name="status"),
                      CheckConstraint("size_bytes >= 0", name="size"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(300), nullable=False)
    safe_filename: Mapped[str] = mapped_column(String(160), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(200), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="extracted", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    pages: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    summary: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)

    building: Mapped[Building] = relationship(back_populates="documents")


class ExtractedDocumentData(UUIDPk, Timestamped, Base):
    """A fact read from a document, with where it came from and how sure the extraction is.

    confidence: stated (the document states the value), derived (computed from stated values, e.g. kWh from kWh/m² ×
    area), inferred (implied by wording, e.g. 'no gas' because heating is electric). Nothing here becomes verified until
    a person confirms it."""
    __tablename__ = "extracted_document_data"
    __table_args__ = (CheckConstraint(in_list("confidence", CONFIDENCE), name="confidence"),
                      CheckConstraint(in_list("verification_status", VERIFICATION), name="verification"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="CASCADE"), index=True)
    source_name: Mapped[str] = mapped_column(String(300), nullable=False)
    field: Mapped[str] = mapped_column(String(60), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    numeric_value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(30))
    page: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(60), nullable=False)
    confidence: Mapped[str] = mapped_column(String(10), nullable=False)
    verification_status: Mapped[str] = mapped_column(String(12), default="unverified", nullable=False)
    verified_by: Mapped[str | None] = mapped_column(String(120))
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class EquipmentItem(UUIDPk, Timestamped, Base):
    """Plant and equipment on site, from the manual (with provenance) or entered by hand."""
    __tablename__ = "equipment_inventory"
    __table_args__ = (CheckConstraint(in_list("confidence", CONFIDENCE), name="confidence"),
                      CheckConstraint(in_list("verification_status", VERIFICATION), name="verification"),
                      CheckConstraint("quantity IS NULL OR quantity >= 0", name="quantity"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    equipment_type: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int | None] = mapped_column(Integer)
    capacity: Mapped[float | None] = mapped_column(Float)
    capacity_unit: Mapped[str | None] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(10), default="manual", nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    page: Mapped[int | None] = mapped_column(Integer)
    quote: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[str] = mapped_column(String(10), default="stated", nullable=False)
    verification_status: Mapped[str] = mapped_column(String(12), default="unverified", nullable=False)
    equipment_code: Mapped[str | None] = mapped_column(String(60))
    location: Mapped[str | None] = mapped_column(String(200))
    manufacturer: Mapped[str | None] = mapped_column(String(120))
    sheet: Mapped[str | None] = mapped_column(String(120))

    point_links: Mapped[list[EquipmentPointLink]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    strategy_links: Mapped[list[EquipmentStrategyLink]] = relationship(cascade="all, delete-orphan", passive_deletes=True)

    @property
    def evidence_status(self) -> str:
        """VERIFIED once a person confirmed it; otherwise INFERRED from a document (or NOT_APPLICABLE when rejected)."""
        if self.verification_status == "confirmed":
            return "VERIFIED"
        if self.verification_status == "rejected":
            return "NOT_APPLICABLE"
        return "INFERRED"


class EquipmentPointLink(UUIDPk, Base):
    """A BMS point (by tag) that belongs to an equipment item."""
    __tablename__ = "equipment_point_links"
    __table_args__ = (UniqueConstraint("equipment_id", "tag"),)

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    equipment_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("equipment_inventory.id", ondelete="CASCADE"), nullable=False)
    tag: Mapped[str] = mapped_column(String(80), nullable=False)
    source: Mapped[str] = mapped_column(String(10), default="user", nullable=False)


class EquipmentStrategyLink(UUIDPk, Base):
    """An optimisation strategy (1-20) that acts on an equipment item."""
    __tablename__ = "equipment_strategy_links"
    __table_args__ = (UniqueConstraint("equipment_id", "strategy_n"),
                      CheckConstraint("strategy_n >= 1 AND strategy_n <= 20", name="strategy_n"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    equipment_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("equipment_inventory.id", ondelete="CASCADE"), nullable=False)
    strategy_n: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(10), default="user", nullable=False)
