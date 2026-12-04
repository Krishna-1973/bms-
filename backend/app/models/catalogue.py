"""Read-only methodology catalogues, seeded from engines/data by migration 0002 (see services/catalogue_service.py).

The JSON files stay the source the engines read; catalogue_version is their checksum, and the app refuses to start
when the seeded catalogue and the code disagree."""
from __future__ import annotations

from sqlalchemy import CheckConstraint, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JSONType, Timestamped, UUIDPk, in_list


class OptimisationStrategy(UUIDPk, Timestamped, Base):
    """The 20 NSW OEH 2015/0317 strategies with their control logic, guard-rails, fallback, KPI and commissioning test."""
    __tablename__ = "optimisation_strategies"
    __table_args__ = (UniqueConstraint("catalogue_version", "n"),)

    catalogue_version: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    n: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(120))
    phase: Mapped[str | None] = mapped_column(String(120))
    saving: Mapped[str | None] = mapped_column(String(120))
    logic: Mapped[str | None] = mapped_column(Text)
    guard: Mapped[str | None] = mapped_column(Text)
    fallback: Mapped[str | None] = mapped_column(Text)
    kpi: Mapped[str | None] = mapped_column(Text)
    commissioning: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSONType, nullable=False)


class AirahRequirement(UUIDPk, Timestamped, Base):
    """One point of the AIRAH DA28 traceability matrix and the strategies that read or write it."""
    __tablename__ = "airah_requirements"
    __table_args__ = (UniqueConstraint("catalogue_version", "tag"),)

    catalogue_version: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    tag: Mapped[str] = mapped_column(String(80), nullable=False)
    point_id: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    equipment: Mapped[str | None] = mapped_column(String(120))
    object_type: Mapped[str | None] = mapped_column(String(40))
    direction: Mapped[str | None] = mapped_column(String(8))
    strategies: Mapped[list] = mapped_column(JSONType, nullable=False)
    data: Mapped[dict] = mapped_column(JSONType, nullable=False)


G36_KINDS = ("point", "clause")


class AshraeG36Requirement(UUIDPk, Timestamped, Base):
    """A G36-2021 point (kind=point) or a §5 sequence clause with its input / output points (kind=clause)."""
    __tablename__ = "ashrae_g36_requirements"
    __table_args__ = (UniqueConstraint("catalogue_version", "kind", "code"), CheckConstraint(in_list("kind", G36_KINDS), name="kind"))

    catalogue_version: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    section: Mapped[str | None] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)
    equipment: Mapped[str | None] = mapped_column(String(120))
    data: Mapped[dict] = mapped_column(JSONType, nullable=False)
