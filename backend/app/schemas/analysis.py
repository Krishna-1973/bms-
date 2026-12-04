from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .common import Framework


class RunRequest(BaseModel):
    project_id: uuid.UUID | None = Field(default=None, description="Defaults to the building's default assessment")
    tz_offset_minutes: int | None = Field(default=None, ge=-840, le=840,
                                          description="JS Date.getTimezoneOffset() of the browser, for report timestamps")


class RunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    building_id: uuid.UUID
    project_id: uuid.UUID
    framework: Framework
    status: str
    input_fingerprint: str
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    overall: int | None = None
    stale: bool | None = None
    ai_status: str | None = Field(default=None, description="AI findings of the run: pending, running, done, partial, "
                                                            "unavailable or failed")


class RunOut(RunSummary):
    """results: the analysis R object with F (finance) and NAB (NABERS); NaN / Infinity become null."""
    results: dict[str, Any] | None = None
    meta: str | None = None


class RunAccepted(BaseModel):
    run_id: uuid.UUID
    status: str
    status_url: str


class CompleteOut(BaseModel):
    runs: list[RunOut]
