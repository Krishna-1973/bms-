from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from .base import FRAMEWORKS, Base, JSONType, Timestamped, UTCDateTime, UUIDPk, in_list

# executive and detailed_gap are per framework; overview is the optional combined management summary (framework BOTH)
REPORT_KINDS = ("executive", "detailed_gap", "overview")
REPORT_FRAMEWORKS = (*FRAMEWORKS, "BOTH")
REPORT_STATUSES = ("queued", "rendering", "ready", "failed")
VALIDATION_STATUSES = ("pending", "passed", "warnings", "failed")


class GeneratedReport(UUIDPk, Timestamped, Base):
    """A rendered report kept for history. version counts up per project, framework and kind.

    data_version is the input fingerprint of the analysis run(s) it was rendered from; validation holds the automated
    checks run before the files were stored. A report can be approved only when no critical check failed."""
    __tablename__ = "generated_reports"
    __table_args__ = (UniqueConstraint("project_id", "framework", "kind", "version"),
                      CheckConstraint(in_list("framework", REPORT_FRAMEWORKS), name="framework"),
                      CheckConstraint(in_list("kind", REPORT_KINDS), name="kind"),
                      CheckConstraint(in_list("status", REPORT_STATUSES), name="status"),
                      CheckConstraint(in_list("validation_status", VALIDATION_STATUSES), name="validation_status"),
                      Index("ix_generated_reports_project", "project_id", "framework", "kind"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("analysis_runs.id", ondelete="CASCADE"), index=True, nullable=False)
    run_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    framework: Mapped[str] = mapped_column(String(8), nullable=False)
    kind: Mapped[str] = mapped_column(String(14), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="queued", nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    formats: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    html_key: Mapped[str | None] = mapped_column(String(200))
    html_sha256: Mapped[str | None] = mapped_column(String(64))
    html_size: Mapped[int | None] = mapped_column(Integer)
    pdf_key: Mapped[str | None] = mapped_column(String(200))
    pdf_sha256: Mapped[str | None] = mapped_column(String(64))
    pdf_size: Mapped[int | None] = mapped_column(Integer)
    pdf_error: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(120), default="local", nullable=False)
    data_version: Mapped[str | None] = mapped_column(String(64))
    validation_status: Mapped[str] = mapped_column(String(10), default="pending", nullable=False)
    validation: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(120))
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    reviewed_by: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    # AI-drafted blocks as rendered (validated text with the engine figures filled in), so a re-render shows the same text
    narratives: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    # engine and catalogue version of the run, and the headline figures as rendered (compared across the report pair)
    calc_version: Mapped[str | None] = mapped_column(String(80))
    kpis: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    pdf_engine: Mapped[str | None] = mapped_column(String(20))
    # layout version of the detailed gap analysis template (null for the other kinds)
    template_version: Mapped[str | None] = mapped_column(String(40))
