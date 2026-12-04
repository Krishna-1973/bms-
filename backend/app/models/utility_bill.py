"""Monthly utility records. They are derived from the building's bill text (which stays editable, as in the original)
and replaced in one transaction whenever that text changes; the period is unique per building and utility."""
from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, Float, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, Timestamped, UUIDPk


class _Bill(UUIDPk, Timestamped):
    period: Mapped[str] = mapped_column(String(40), nullable=False)
    cost: Mapped[float | None] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(Text)


class ElectricityBill(_Bill, Base):
    __tablename__ = "electricity_bills"
    __table_args__ = (UniqueConstraint("building_id", "period"),
                      CheckConstraint("kwh IS NULL OR kwh >= 0", name="kwh"),
                      CheckConstraint("power_factor IS NULL OR (power_factor > 0 AND power_factor <= 1)", name="pf"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    kwh: Mapped[float | None] = mapped_column(Float)
    peak_kw: Mapped[float | None] = mapped_column(Float)
    peak_kva: Mapped[float | None] = mapped_column(Float)
    power_factor: Mapped[float | None] = mapped_column(Float)
    demand_charge: Mapped[float | None] = mapped_column(Float)


class GasBill(_Bill, Base):
    __tablename__ = "gas_bills"
    __table_args__ = (UniqueConstraint("building_id", "period"), CheckConstraint("kwh IS NULL OR kwh >= 0", name="kwh"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    raw_value: Mapped[float | None] = mapped_column(Float)
    raw_unit: Mapped[str | None] = mapped_column(String(20))
    kwh: Mapped[float | None] = mapped_column(Float)


class WaterBill(_Bill, Base):
    __tablename__ = "water_bills"
    __table_args__ = (UniqueConstraint("building_id", "period"), CheckConstraint("kl IS NULL OR kl >= 0", name="kl"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    raw_value: Mapped[float | None] = mapped_column(Float)
    raw_unit: Mapped[str | None] = mapped_column(String(20))
    kl: Mapped[float | None] = mapped_column(Float)
