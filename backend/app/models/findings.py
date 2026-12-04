"""Evidence-graded findings proposed by the local model, the evidence each one cites, requirement sets imported from a
reference workbook, and the evidence a report cites.

AI findings never change engine numbers. rule_severity (from the documented prioritisation rules) is the severity used;
ai_severity is kept for review only."""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import FRAMEWORKS, Base, JSONType, Timestamped, UUIDPk, in_list

EVIDENCE_STATUSES = ("VERIFIED", "MAPPED_UNVERIFIED", "INFERRED", "MISSING", "CONFLICTING", "NOT_APPLICABLE")
SEVERITIES = ("Critical", "High", "Medium", "Low", "Informational")
FINDING_VALIDATION = ("accepted", "downgraded", "rejected")


class RequirementSet(UUIDPk, Timestamped, Base):
    """Requirements read from an uploaded reference workbook (e.g. a G36 requirements list), versioned per project."""
    __tablename__ = "requirement_sets"
    __table_args__ = (UniqueConstraint("project_id", "framework", "version"),
                      CheckConstraint(in_list("framework", FRAMEWORKS), name="framework"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    framework: Mapped[str] = mapped_column(String(8), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    sheet: Mapped[str | None] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    n_items: Mapped[int] = mapped_column(Integer, nullable=False)
    items: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    actor: Mapped[str] = mapped_column(String(120), default="local", nullable=False)


class AiFinding(UUIDPk, Timestamped, Base):
    __tablename__ = "ai_findings"
    __table_args__ = (CheckConstraint(in_list("framework", FRAMEWORKS), name="framework"),
                      CheckConstraint(in_list("verification_status", EVIDENCE_STATUSES), name="verification_status"),
                      CheckConstraint(in_list("rule_severity", SEVERITIES), name="rule_severity"),
                      CheckConstraint(in_list("validation_status", FINDING_VALIDATION), name="validation_status"),
                      CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence"),
                      Index("ix_ai_findings_run_seq", "run_id", "seq"))

    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False)
    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    ai_task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("ai_tasks.id", ondelete="SET NULL"))
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    finding_id: Mapped[str] = mapped_column(String(40), nullable=False)
    framework: Mapped[str] = mapped_column(String(8), nullable=False)
    scope: Mapped[str] = mapped_column(String(40), nullable=False)
    requirement_reference: Mapped[str] = mapped_column(String(120), nullable=False)
    equipment: Mapped[str | None] = mapped_column(String(200))
    finding_title: Mapped[str] = mapped_column(String(200), nullable=False)
    expected_condition: Mapped[str] = mapped_column(Text, nullable=False)
    actual_condition: Mapped[str] = mapped_column(Text, nullable=False)
    gap_description: Mapped[str] = mapped_column(Text, nullable=False)
    ai_severity: Mapped[str] = mapped_column(String(14), nullable=False)
    rule_severity: Mapped[str] = mapped_column(String(14), nullable=False)
    rule: Mapped[str] = mapped_column(String(80), nullable=False)
    priority: Mapped[str] = mapped_column(String(14), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    verification_status: Mapped[str] = mapped_column(String(20), nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    verification_method: Mapped[str] = mapped_column(Text, nullable=False)
    points_referenced: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(12), nullable=False)
    validation_notes: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    model: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str | None] = mapped_column(String(20))

    evidence: Mapped[list[FindingEvidence]] = relationship(cascade="all, delete-orphan", passive_deletes=True,
                                                           order_by="FindingEvidence.ordinal")


class FindingEvidence(UUIDPk, Base):
    """One cited excerpt. Location comes from the stored chunk; the quote was checked to appear in it."""
    __tablename__ = "finding_evidence"

    finding_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("ai_findings.id", ondelete="CASCADE"), index=True, nullable=False)
    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("document_chunks.id", ondelete="SET NULL"))
    document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    document_name: Mapped[str] = mapped_column(String(300), nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    sheet: Mapped[str | None] = mapped_column(String(120))
    cell_range: Mapped[str | None] = mapped_column(String(40))
    section: Mapped[str | None] = mapped_column(String(300))
    quote: Mapped[str] = mapped_column(Text, nullable=False)


class ReportEvidence(UUIDPk, Base):
    """A source document or cited excerpt that a generated report relies on."""
    __tablename__ = "report_evidence"
    __table_args__ = (Index("ix_report_evidence_report", "report_id", "ordinal"),)

    report_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("generated_reports.id", ondelete="CASCADE"), nullable=False)
    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="SET NULL"))
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("document_chunks.id", ondelete="SET NULL"))
    document_name: Mapped[str] = mapped_column(String(300), nullable=False)
    document_sha256: Mapped[str | None] = mapped_column(String(64))
    page: Mapped[int | None] = mapped_column(Integer)
    sheet: Mapped[str | None] = mapped_column(String(120))
    cell_range: Mapped[str | None] = mapped_column(String(40))
    label: Mapped[str | None] = mapped_column(Text)
