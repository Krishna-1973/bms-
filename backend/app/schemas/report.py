from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Format = Literal["html", "pdf"]
ALL_FORMATS: list[Format] = ["html", "pdf"]
ReportFramework = Literal["AIRAH", "G36", "BOTH"]


class ReportRequest(BaseModel):
    framework: Literal["AIRAH", "G36", "airah", "ashrae-g36"]
    project_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = Field(None, description="Render from this analysis run (a succeeded, current run of the "
                                                       "project and framework); default: the latest valid run")
    formats: list[Format] = Field(default_factory=ALL_FORMATS.copy, min_length=1)
    ai_summary: bool = Field(True, description="Draft the narrative block with the local model (can take minutes); "
                                               "false renders straight away and labels the block as not generated")


class OverviewRequest(BaseModel):
    """The combined management overview needs a current analysis of both frameworks; their figures are shown side by
    side and never added together."""
    project_id: uuid.UUID | None = None
    formats: list[Format] = Field(default_factory=ALL_FORMATS.copy, min_length=1)


class ValidationCheck(BaseModel):
    id: str
    label: str
    critical: bool
    ok: bool
    detail: str = ""


class ReportValidation(BaseModel):
    # the detailed gap analysis adds "summary" (one PASS / FAIL / WARN row per check) and its PDF checks
    model_config = ConfigDict(extra="allow")

    status: Literal["pending", "passed", "warnings", "failed"] = "pending"
    checks: list[ValidationCheck] = Field(default_factory=list)
    warnings: list[ValidationCheck] = Field(default_factory=list)
    failed: list[str] = Field(default_factory=list)


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    building_id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID
    run_ids: list[uuid.UUID] = Field(default_factory=list)
    framework: ReportFramework
    kind: str
    version: int
    status: str
    title: str
    html_available: bool = False
    pdf_available: bool = False
    html_sha256: str | None = None
    pdf_sha256: str | None = None
    html_size: int | None = None
    pdf_size: int | None = None
    pdf_error: str | None = None
    error: str | None = None
    created_at: datetime
    data_version: str | None = None
    validation_status: str = "pending"
    validation: ReportValidation = Field(default_factory=ReportValidation)
    approved_by: str | None = None
    approved_at: datetime | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    calc_version: str | None = None
    kpis: dict = Field(default_factory=dict)
    page_count: int | None = None
    pdf_engine: str | None = None
    template_version: str | None = None
    lifecycle: Literal["generating", "generated", "validated", "reviewed", "approved", "failed"] = "generating"


class ReportPairOut(BaseModel):
    """The executive report and detailed gap analysis rendered from one analysis run."""
    run_id: uuid.UUID
    executive: ReportOut
    detailed_gap: ReportOut


class SnapshotOut(BaseModel):
    """The immutable assessment snapshot an analysis run represents: its inputs, version and headline results."""
    run_id: uuid.UUID
    building_id: uuid.UUID
    project_id: uuid.UUID
    framework: str
    status: str
    created_at: datetime
    finished_at: datetime | None = None
    input_fingerprint: str
    catalogue_version: str | None = None
    calc_version: str
    stale: bool
    overall: float | None = None
    scores: dict = Field(default_factory=dict)
    annual_savings: float | None = None
    annual_kwh_savings: float | None = None
    gap_count: int | None = None
    inputs: dict = Field(default_factory=dict)
    reports: list[ReportOut] = Field(default_factory=list)


class ReportEvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ordinal: int
    role: str
    document_id: uuid.UUID | None = None
    chunk_id: uuid.UUID | None = None
    document_name: str
    document_sha256: str | None = None
    page: int | None = None
    sheet: str | None = None
    cell_range: str | None = None
    label: str | None = None
