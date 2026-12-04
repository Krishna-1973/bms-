from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Date, Float, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, Timestamped, UUIDPk, in_list

if TYPE_CHECKING:
    from .building import Building

PROJECT_STATUSES = ("active", "completed", "archived")


class Project(UUIDPk, Timestamped, Base):
    """An assessment engagement on a building. Owns its analysis runs, financial assumptions and generated reports."""
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("building_id", "name"), CheckConstraint(in_list("status", PROJECT_STATUSES), name="status"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)

    building: Mapped[Building] = relationship(back_populates="projects")
    assumptions: Mapped[FinancialAssumptions] = relationship(back_populates="project", uselist=False, cascade="all, delete-orphan",
                                                            passive_deletes=True)


class FinancialAssumptions(UUIDPk, Timestamped, Base):
    """The finance form of the original (no-capex mode, unit costs, platform fee, escalation, discount, period, carbon)."""
    __tablename__ = "financial_assumptions"
    __table_args__ = (
        CheckConstraint("(pt IS NULL OR pt >= 0) AND (cx IS NULL OR cx >= 0) AND (plat IS NULL OR plat >= 0) "
                        "AND (tar IS NULL OR tar >= 0)", name="costs_non_negative"),
        CheckConstraint("(grid IS NULL OR grid >= 0) AND (gas_co2 IS NULL OR gas_co2 >= 0)", name="factors_non_negative"),
        CheckConstraint("yrs IS NULL OR (yrs >= 1 AND yrs <= 25)", name="yrs"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), unique=True, nullable=False)
    no_capex: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    pt: Mapped[float | None] = mapped_column(Float)
    cx: Mapped[float | None] = mapped_column(Float)
    plat: Mapped[float | None] = mapped_column(Float)
    tar: Mapped[float | None] = mapped_column(Float)
    esc: Mapped[float | None] = mapped_column(Float)
    disc: Mapped[float | None] = mapped_column(Float)
    yrs: Mapped[float | None] = mapped_column(Float)
    grid: Mapped[float | None] = mapped_column(Float)
    gas_co2: Mapped[float | None] = mapped_column(Float)

    project: Mapped[Project] = relationship(back_populates="assumptions")

    FIELDS = ("no_capex", "pt", "cx", "plat", "tar", "esc", "disc", "yrs", "grid", "gas_co2")

    def as_settings(self) -> dict:
        return {k: getattr(self, k) for k in self.FIELDS}
