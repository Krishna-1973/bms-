"""Structured responses the local model must return. Every response is validated with these models; anything that does
not validate is retried (a limited number of times) and then rejected, never accepted as-is."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EvidenceStatus = Literal["VERIFIED", "MAPPED_UNVERIFIED", "INFERRED", "MISSING", "CONFLICTING", "NOT_APPLICABLE"]
EVIDENCE_STATUSES: tuple[str, ...] = ("VERIFIED", "MAPPED_UNVERIFIED", "INFERRED", "MISSING", "CONFLICTING", "NOT_APPLICABLE")
Severity = Literal["Critical", "High", "Medium", "Low", "Informational"]
SEVERITIES: tuple[str, ...] = ("Critical", "High", "Medium", "Low", "Informational")
Priority = Literal["Immediate", "Short term", "Medium term", "Long term"]
REFERENCE_KIND = Literal["functional_description", "reference_standard", "energy_audit", "equipment_schedule", "bms_export",
                         "trend_log", "other"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Citation(_Strict):
    """A quote from one retrieved chunk. The quote must appear in that chunk (checked after the response)."""
    chunk_id: str = Field(min_length=8, max_length=64)
    quote: str = Field(min_length=8, max_length=600)


class Finding(_Strict):
    finding_id: str = Field(default="", max_length=40)
    framework: Literal["AIRAH", "G36"]
    requirement_reference: str = Field(min_length=1, max_length=120)
    equipment: str = Field(default="", max_length=200)
    finding_title: str = Field(min_length=5, max_length=200)
    expected_condition: str = Field(min_length=3, max_length=1500)
    actual_condition: str = Field(min_length=3, max_length=1500)
    gap_description: str = Field(min_length=3, max_length=2000)
    severity: Severity
    priority: Priority
    evidence: list[Citation] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0, le=1)
    verification_status: EvidenceStatus
    recommended_action: str = Field(min_length=3, max_length=1500)
    verification_method: str = Field(min_length=3, max_length=1000)
    points_referenced: list[str] = Field(default_factory=list, max_length=40)


class FindingsResponse(_Strict):
    findings: list[Finding] = Field(default_factory=list, max_length=12)


class ClassificationResponse(_Strict):
    kind: REFERENCE_KIND
    title: str = Field(default="", max_length=300)
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(min_length=3, max_length=500)
    evidence: list[Citation] = Field(default_factory=list, max_length=3)


BuildingField = Literal["address", "building_type", "floors", "occupancy", "energy_sources", "hvac_system_types", "bms_platform",
                        "control_systems", "floor_area", "operating_hours"]


class BuildingFact(_Strict):
    field: BuildingField
    value: str = Field(min_length=1, max_length=300)
    unit: str = Field(default="", max_length=30)
    evidence: list[Citation] = Field(min_length=1, max_length=3)


class BuildingInfoResponse(_Strict):
    facts: list[BuildingFact] = Field(default_factory=list, max_length=20)


class EquipmentEntry(_Strict):
    equipment_code: str = Field(default="", max_length=60)
    name: str = Field(min_length=2, max_length=200)
    equipment_type: str = Field(min_length=2, max_length=60)
    location: str = Field(default="", max_length=200)
    capacity: float | None = Field(default=None, ge=0)
    capacity_unit: str = Field(default="", max_length=20)
    manufacturer: str = Field(default="", max_length=120)
    evidence: list[Citation] = Field(min_length=1, max_length=3)


class EquipmentResponse(_Strict):
    equipment: list[EquipmentEntry] = Field(default_factory=list, max_length=40)


class PointObservation(_Strict):
    tag: str = Field(min_length=1, max_length=80)
    observation: str = Field(min_length=3, max_length=800)
    verification_status: EvidenceStatus
    evidence: list[Citation] = Field(min_length=1, max_length=3)


class PointsResponse(_Strict):
    observations: list[PointObservation] = Field(default_factory=list, max_length=30)


class Recommendation(_Strict):
    gap_ref: str = Field(min_length=1, max_length=40)
    action: str = Field(min_length=3, max_length=1200)
    verification_method: str = Field(min_length=3, max_length=800)
    evidence: list[Citation] = Field(default_factory=list, max_length=4)


class RecommendationsResponse(_Strict):
    recommendations: list[Recommendation] = Field(default_factory=list, max_length=20)


class NarrativeParagraph(_Strict):
    heading: str = Field(default="", max_length=120)
    text: str = Field(min_length=10, max_length=2500)
    evidence: list[Citation] = Field(default_factory=list, max_length=6)


class NarrativeResponse(_Strict):
    paragraphs: list[NarrativeParagraph] = Field(min_length=1, max_length=8)


class ReviewIssue(_Strict):
    severity: Literal["critical", "warning", "info"]
    description: str = Field(min_length=3, max_length=600)
    location: str = Field(default="", max_length=200)


class ReviewResponse(_Strict):
    consistent: bool
    issues: list[ReviewIssue] = Field(default_factory=list, max_length=30)


class ChatResponse(_Strict):
    answer: str = Field(min_length=1, max_length=4000)
    citations: list[Citation] = Field(default_factory=list, max_length=8)
    insufficient_evidence: bool = False
