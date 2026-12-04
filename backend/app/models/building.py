from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import FRAMEWORKS, Base, JSONType, Timestamped, UUIDPk, in_list

if TYPE_CHECKING:
    from .analysis import AnalysisRun
    from .document import BuildingDocument, EquipmentItem, ExtractedDocumentData
    from .matrix import MatrixUpload
    from .point import BmsPoint, PointMapping
    from .project import Project
    from .report import GeneratedReport
    from .utility_bill import ElectricityBill, GasBill, WaterBill


class Building(UUIDPk, Timestamped, Base):
    """Root of all building data: every other table carries building_id and is deleted with it."""
    __tablename__ = "buildings"
    __table_args__ = (CheckConstraint(in_list("basis", FRAMEWORKS), name="basis"),)

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    basis: Mapped[str] = mapped_column(String(8), default="AIRAH", nullable=False)
    banner: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    profile: Mapped[BuildingProfile] = relationship(back_populates="building", uselist=False, cascade="all, delete-orphan",
                                                    passive_deletes=True)
    projects: Mapped[list[Project]] = relationship(back_populates="building", cascade="all, delete-orphan", passive_deletes=True)
    documents: Mapped[list[BuildingDocument]] = relationship(back_populates="building", cascade="all, delete-orphan",
                                                             passive_deletes=True)
    extracted: Mapped[list[ExtractedDocumentData]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    equipment: Mapped[list[EquipmentItem]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    electricity_bills: Mapped[list[ElectricityBill]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    gas_bills: Mapped[list[GasBill]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    water_bills: Mapped[list[WaterBill]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    bms_points: Mapped[list[BmsPoint]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    mappings: Mapped[list[PointMapping]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    matrices: Mapped[list[MatrixUpload]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    runs: Mapped[list[AnalysisRun]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    reports: Mapped[list[GeneratedReport]] = relationship(cascade="all, delete-orphan", passive_deletes=True)


class BuildingProfile(Timestamped, Base):
    """Site settings and the editable utility / manual text the engines read. Bill rows are derived from the text."""
    __tablename__ = "building_profiles"
    __table_args__ = (
        CheckConstraint("area IS NULL OR area >= 0", name="area"),
        CheckConstraint("hours IS NULL OR (hours >= 0 AND hours <= 168)", name="hours"),
        CheckConstraint("hvac IS NULL OR (hvac >= 0 AND hvac <= 100)", name="hvac"),
        CheckConstraint("gas_heat IS NULL OR (gas_heat >= 0 AND gas_heat <= 100)", name="gas_heat"),
        CheckConstraint("tower_w IS NULL OR (tower_w >= 0 AND tower_w <= 100)", name="tower_w"),
        CheckConstraint("floors IS NULL OR (floors >= 0 AND floors <= 500)", name="floors"),
    )

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), primary_key=True)
    site_name: Mapped[str | None] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(20), default="£|en-GB", nullable=False)
    area: Mapped[float | None] = mapped_column(Float)
    hours: Mapped[float | None] = mapped_column(Float)
    bench: Mapped[float | None] = mapped_column(Float)
    hvac: Mapped[float | None] = mapped_column(Float)
    dem: Mapped[float | None] = mapped_column(Float)
    rate: Mapped[float | None] = mapped_column(Float)
    gas_heat: Mapped[float | None] = mapped_column(Float)
    gas_rate: Mapped[float | None] = mapped_column(Float)
    tower_w: Mapped[float | None] = mapped_column(Float)
    wat_rate: Mapped[float | None] = mapped_column(Float)
    user_fields: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    nabers_on: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    nabers_type: Mapped[str] = mapped_column(String(8), default="75", nullable=False)
    nabers_ref: Mapped[float | None] = mapped_column(Float, default=75)
    manual_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    manual_name: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    manual_document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    bill_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    gas_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    water_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # descriptive profile (not read by the engines): entered by the user or confirmed from extracted facts
    address: Mapped[str | None] = mapped_column(String(300))
    building_type: Mapped[str | None] = mapped_column(String(80))
    floors: Mapped[int | None] = mapped_column(Integer)
    occupancy: Mapped[str | None] = mapped_column(String(200))
    energy_sources: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    hvac_system_types: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    bms_platform: Mapped[str | None] = mapped_column(String(120))
    control_systems: Mapped[str | None] = mapped_column(String(300))

    building: Mapped[Building] = relationship(back_populates="profile")
