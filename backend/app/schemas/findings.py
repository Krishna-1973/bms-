from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FindingEvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    document_name: str
    page: int | None = None
    sheet: str | None = None
    cell_range: str | None = None
    section: str | None = None
    quote: str


class FindingOut(BaseModel):
    """An AI finding after validation. severity is rule_severity (docs/GAP_PRIORITISATION.md); ai_severity is what the
    model suggested and is shown for review only."""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    run_id: uuid.UUID
    seq: int
    finding_id: str
    framework: str
    scope: str
    requirement_reference: str
    equipment: str | None = None
    finding_title: str
    expected_condition: str
    actual_condition: str
    gap_description: str
    rule_severity: str
    rule: str
    ai_severity: str
    priority: str
    confidence: float
    verification_status: str
    recommended_action: str
    verification_method: str
    points_referenced: list[str]
    validation_status: str
    validation_notes: list[str]
    model: str | None = None
    prompt_version: str | None = None
    created_at: datetime
    evidence: list[FindingEvidenceOut] = Field(default_factory=list)


class GapOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    seq: int
    layer: str
    strategy_n: int | None = None
    title: str
    standard: str | None = None
    observed: str | None = None
    evidence: list[Any] = Field(default_factory=list)
    action: str | None = None
    priority: str
    category: str | None = None
    category_rule: str | None = None
    evidence_status: str | None = None
    discipline: str
    verification: str | None = None
    annual_value: float | None = None
    kwh: float | None = None
    unlock_value: float | None = None


class RunEvidenceOut(BaseModel):
    run_id: uuid.UUID
    framework: str
    ai_status: str
    ai_summary: dict[str, Any]
    evidence: dict[str, Any]


class EnrichAccepted(BaseModel):
    run_id: uuid.UUID
    ai_status: str
    status_url: str


class RequirementSetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    document_id: uuid.UUID | None = None
    framework: str
    version: int
    name: str
    sheet: str | None = None
    active: bool
    n_items: int
    created_at: datetime


class RequirementSetDetail(RequirementSetOut):
    items: list[dict[str, Any]]


class RequirementImportIn(BaseModel):
    document_id: uuid.UUID
    project_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=300)
    sheet: str | None = Field(default=None, max_length=120)
