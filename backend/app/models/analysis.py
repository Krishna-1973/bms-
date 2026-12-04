from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import FRAMEWORKS, Base, JSONType, Timestamped, UTCDateTime, UUIDPk, in_list

RUN_STATUSES = ("queued", "running", "succeeded", "failed")
AI_STATUSES = ("pending", "running", "done", "partial", "unavailable", "failed")


class AnalysisRun(UUIDPk, Timestamped, Base):
    """One engine run for one framework. inputs is the snapshot the engines ran on; input_fingerprint hashes it so a
    report can tell whether the building data changed since."""
    __tablename__ = "analysis_runs"
    __table_args__ = (CheckConstraint(in_list("framework", FRAMEWORKS), name="framework"),
                      CheckConstraint(in_list("status", RUN_STATUSES), name="status"),
                      CheckConstraint(in_list("ai_status", AI_STATUSES), name="ai_status"),
                      Index("ix_analysis_runs_project_framework", "project_id", "framework", "created_at"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    framework: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="queued", nullable=False)
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    inputs: Mapped[dict] = mapped_column(JSONType, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(120), default="local", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # deterministic evidence layer computed with the run (strategy / clause breakdown, conflicts, coverage)
    evidence: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    # AI enrichment of this run: pending, running, done, partial, unavailable, failed
    ai_status: Mapped[str] = mapped_column(String(12), default="pending", nullable=False)
    ai_summary: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)

    result: Mapped[AnalysisResult | None] = relationship(back_populates="run", uselist=False, cascade="all, delete-orphan",
                                                         passive_deletes=True)


class AnalysisResult(UUIDPk, Timestamped, Base):
    """The engine output R (with R.F finance and R.NAB NABERS); NaN / Infinity are stored as strings."""
    __tablename__ = "analysis_results"

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("analysis_runs.id", ondelete="CASCADE"), unique=True, nullable=False)
    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    overall: Mapped[int] = mapped_column(Integer, nullable=False)
    scores: Mapped[dict] = mapped_column(JSONType, nullable=False)
    annual_savings: Mapped[float | None] = mapped_column(Float)
    annual_kwh_savings: Mapped[float | None] = mapped_column(Float)
    gap_count: Mapped[int] = mapped_column(Integer, nullable=False)
    meta: Mapped[str] = mapped_column(Text, nullable=False)
    results: Mapped[dict] = mapped_column(JSONType, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="result")


class IdentifiedGap(UUIDPk, Timestamped, Base):
    __tablename__ = "identified_gaps"
    __table_args__ = (Index("ix_identified_gaps_run_seq", "run_id", "seq"),)

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False)
    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    layer: Mapped[str] = mapped_column(String(2), nullable=False)
    strategy_n: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    standard: Mapped[str | None] = mapped_column(Text)
    observed: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    action: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(10), nullable=False)
    discipline: Mapped[str] = mapped_column(String(40), nullable=False)
    verification: Mapped[str | None] = mapped_column(Text)
    annual_value: Mapped[float | None] = mapped_column(Float)
    kwh: Mapped[float | None] = mapped_column(Float)
    unlock_value: Mapped[float | None] = mapped_column(Float)
    # five-level category from the documented prioritisation rules (docs/GAP_PRIORITISATION.md); priority above is the
    # original engine's High / Medium / Low and is kept unchanged
    category: Mapped[str | None] = mapped_column(String(14))
    category_rule: Mapped[str | None] = mapped_column(String(80))
    evidence_status: Mapped[str | None] = mapped_column(String(20))


class SavingsOpportunity(UUIDPk, Timestamped, Base):
    __tablename__ = "savings_opportunities"
    __table_args__ = (Index("ix_savings_opportunities_run", "run_id", "strategy_n"),)

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False)
    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    strategy_n: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    phase: Mapped[str | None] = mapped_column(String(120))
    readiness: Mapped[float] = mapped_column(Float, nullable=False)
    kwh: Mapped[float] = mapped_column(Float, nullable=False)
    gas_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    water_kl: Mapped[float] = mapped_column(Float, nullable=False)
    annual_value: Mapped[float] = mapped_column(Float, nullable=False)
    missing_points: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
