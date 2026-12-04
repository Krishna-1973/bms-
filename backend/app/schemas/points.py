from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .common import Framework


class PointRow(BaseModel):
    """A framework requirement point with its mapping status for this building (s: 0 not mapped, 1 mapped,
    2 verified, 3 N/A)."""
    mapping_id: uuid.UUID | None = None
    id: Any = None
    tag: str
    stag: str | None = None
    eq0: str | None = None
    g36: bool = False
    desc: str = ""
    note: Any = None
    eq: str = ""
    sub: str = ""
    obj: str = ""
    dir: str = ""
    nR: int = 0
    nW: int = 0
    uses: int = 0
    s: int = 0
    ref: str = ""
    user: bool = False
    auto: bool = False
    method: str = "default"
    bms_point_id: uuid.UUID | None = None
    verified_by: str | None = None
    verified_at: datetime | None = None


class PointCounts(BaseModel):
    verified: int
    mapped: int
    missing: int
    na: int
    read: int
    write: int
    read_write: int


class MatrixUploadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    framework: Framework
    source: str
    document_id: uuid.UUID | None = None
    is_active: bool
    summary: dict = {}
    created_at: datetime


class MappingsOut(BaseModel):
    framework: Framework
    source: str
    default_file: str
    counts: PointCounts
    g36_mapped: int | None = None
    clause_statuses: int = 0
    points: list[PointRow]


class MatricesOut(BaseModel):
    active: dict[str, MatrixUploadOut | None]
    history: list[MatrixUploadOut]


class MappingUpdate(BaseModel):
    tag: str = Field(min_length=1, max_length=80)
    s: int | None = Field(default=None, ge=0, le=3)
    ref: str | None = Field(default=None, max_length=300)
    bms_point_id: uuid.UUID | None = None


class MappingsUpdate(BaseModel):
    items: list[MappingUpdate] = Field(min_length=1, max_length=2000)


class VerifyRequest(BaseModel):
    ref: str | None = Field(default=None, max_length=300, description="Site object reference confirmed on site")
    note: str | None = Field(default=None, max_length=500)


class BmsPointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    normalised_name: str
    description: str | None = None
    device: str = ""
    object_type: str | None = None
    object_instance: str | None = None
    object_ref: str = ""
    units: str | None = None
    direction: str | None = None
    equipment: str | None = None
    is_duplicate: bool
    source_document_id: uuid.UUID | None = None
    created_at: datetime


class BmsPointUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    units: str | None = Field(default=None, max_length=40)
    direction: str | None = Field(default=None, max_length=8)
    equipment: str | None = Field(default=None, max_length=120)
    is_duplicate: bool | None = None


class PointImportResult(BaseModel):
    document_id: uuid.UUID
    duplicate_file: bool
    rows: int
    created: int
    skipped_duplicates: int
    already_imported: int
    name_collisions: list[str]
    matched: dict[str, int]
    messages: list[str]
