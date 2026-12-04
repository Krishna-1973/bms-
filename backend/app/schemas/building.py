from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from .common import Framework
from .profile import ProfileOut, ProfileState
from .project import ProjectOut


class BuildingCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    basis: Framework = "AIRAH"
    notes: str | None = Field(default=None, max_length=5000)


class BuildingUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    basis: Framework | None = None
    notes: str | None = Field(default=None, max_length=5000)


class BuildingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    basis: Framework
    is_demo: bool
    banner: str | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class LatestRun(BaseModel):
    id: uuid.UUID
    overall: int | None = None
    created_at: datetime


class BuildingSummary(BuildingOut):
    default_project_id: uuid.UUID | None = None
    latest: dict[str, LatestRun] = {}


class BuildingDetail(BuildingSummary):
    profile: ProfileOut
    state: ProfileState
    projects: list[ProjectOut]
