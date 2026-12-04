from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from .profile import ProfileOut, ProfileState

Utility = Literal["electricity", "gas", "water"]


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    status: str
    error: str | None = None
    page_count: int | None = None
    summary: dict = {}
    created_at: datetime


DocumentKindIn = Literal["auto", "functional_description", "reference_standard", "energy_audit", "equipment_schedule",
                         "bms_export", "trend_log", "other"]
InputKind = Literal["electricity_bill", "gas_bill", "water_bill", "manual", "matrix_airah", "matrix_g36", "pointlist"]
ReferenceKind = Literal["functional_description", "reference_standard", "energy_audit", "equipment_schedule", "bms_export",
                        "trend_log", "other"]


class DocumentsUploadOut(BaseModel):
    documents: list[DocumentOut]
    duplicates: list[uuid.UUID] = []
    messages: list[str] = []


class DocumentStatusOut(BaseModel):
    id: uuid.UUID
    building_id: uuid.UUID
    kind: str
    original_filename: str
    status: str
    error: str | None = None
    title: str | None = None
    page_count: int | None = None
    pages: int | None = None
    tables: int = 0
    chunks: int = 0
    embedded: int = 0
    ocr_pages: list[int] = []
    unreadable_pages: list[int] = []
    warnings: list[str] = []
    index_warning: str | None = None
    classification: dict | None = None
    applied_as: str | None = None
    ai_extraction: dict | None = None
    trend: dict | None = None


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    ordinal: int
    text: str
    page: int | None = None
    sheet: str | None = None
    cell_range: str | None = None
    section: str | None = None
    doc_kind: str
    source: str
    frameworks: list[str] = []
    equipment: list[str] = []
    refs: list[str] = []
    token_estimate: int
    embedded: bool = False


class TableOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ordinal: int
    page: int | None = None
    sheet: str | None = None
    cell_range: str | None = None
    n_rows: int
    n_cols: int
    rows: list[list[str]]


class ApplyIn(BaseModel):
    kind: InputKind


class DocumentKindUpdate(BaseModel):
    kind: ReferenceKind


class ApplyOut(BaseModel):
    document: DocumentOut
    messages: list[str] = []


class UploadResult(BaseModel):
    """messages are short HTML snippets (bold file name, warnings) in the wording of the original app."""
    documents: list[DocumentOut]
    duplicates: list[uuid.UUID] = []
    messages: list[str] = []
    warnings: list[str] = []
    toast: str
    profile: ProfileOut
    state: ProfileState


class BillTextIn(BaseModel):
    text: str = Field(max_length=500_000)


class BillRowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    period: str
    kwh: float | None = None
    peak_kw: float | None = None
    peak_kva: float | None = None
    power_factor: float | None = None
    raw_value: float | None = None
    raw_unit: str | None = None
    kl: float | None = None
    cost: float | None = None
    notes: str | None = None
    source_document_id: uuid.UUID | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def data_basis(self) -> str:
        """measured: read from an uploaded bill document; entered: typed or pasted into the bill text."""
        return "measured" if self.source_document_id else "entered"


class UtilityBills(BaseModel):
    """A month with no bill is reported in missing_months; it is never treated as zero consumption."""
    rows: list[BillRowOut]
    text: str
    error: str = ""
    warnings: list[str] = []
    duplicate_periods: list[str] = []
    missing_months: list[str] = []
    months: int = 0
    measured_months: int = 0
    complete_year: bool = False


class BillsOut(BaseModel):
    electricity: UtilityBills
    gas: UtilityBills
    water: UtilityBills


class ExtractedDataOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID | None = None
    source_name: str
    field: str
    category: str
    value: str
    numeric_value: float | None = None
    unit: str | None = None
    page: int | None = None
    quote: str | None = None
    method: str
    confidence: str
    verification_status: str
    verified_by: str | None = None
    verified_at: datetime | None = None


class ExtractedDataUpdate(BaseModel):
    verification_status: Literal["unverified", "confirmed", "rejected"]


class EquipmentIn(BaseModel):
    equipment_type: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    quantity: int | None = Field(default=None, ge=0, le=100000)
    capacity: float | None = Field(default=None, ge=0)
    capacity_unit: str | None = Field(default=None, max_length=20)
    description: str | None = Field(default=None, max_length=5000)
    equipment_code: str | None = Field(default=None, max_length=60)
    location: str | None = Field(default=None, max_length=200)
    manufacturer: str | None = Field(default=None, max_length=120)
    verification_status: Literal["unverified", "confirmed", "rejected"] = "confirmed"


class EquipmentUpdate(BaseModel):
    equipment_type: str | None = Field(default=None, min_length=1, max_length=60)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    quantity: int | None = Field(default=None, ge=0, le=100000)
    capacity: float | None = Field(default=None, ge=0)
    capacity_unit: str | None = Field(default=None, max_length=20)
    description: str | None = Field(default=None, max_length=5000)
    equipment_code: str | None = Field(default=None, max_length=60)
    location: str | None = Field(default=None, max_length=200)
    manufacturer: str | None = Field(default=None, max_length=120)
    verification_status: Literal["unverified", "confirmed", "rejected"] | None = None


class EquipmentLinksIn(BaseModel):
    """Replace the equipment's point and strategy links."""
    tags: list[str] = Field(default_factory=list, max_length=500)
    strategies: list[int] = Field(default_factory=list, max_length=20)


class EquipmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    equipment_type: str
    name: str
    quantity: int | None = None
    capacity: float | None = None
    capacity_unit: str | None = None
    description: str | None = None
    source: str
    document_id: uuid.UUID | None = None
    page: int | None = None
    quote: str | None = None
    confidence: str
    verification_status: str
    evidence_status: str
    equipment_code: str | None = None
    location: str | None = None
    manufacturer: str | None = None
    sheet: str | None = None
    point_tags: list[str] = Field(default_factory=list)
    strategies: list[int] = Field(default_factory=list)
    created_at: datetime

    @model_validator(mode="before")
    @classmethod
    def _links(cls, v: object) -> object:
        if hasattr(v, "point_links") and not isinstance(v, dict):
            d = {k: getattr(v, k) for k in cls.model_fields if k not in ("point_tags", "strategies") and hasattr(v, k)}
            d["point_tags"] = sorted(link.tag for link in v.point_links)
            d["strategies"] = sorted(link.strategy_n for link in getattr(v, "strategy_links", []))
            return d
        return v


class ManualOut(BaseModel):
    document: DocumentOut | None = None
    manual_name: str
    facts: int
    equipment: int
