from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FinancialAssumptionsIn(BaseModel):
    """The finance form: no-capex mode, unit costs, platform fee, escalation, discount rate, period, carbon factors."""
    no_capex: bool = True
    pt: float | None = Field(default=600, ge=0, description="Cost per point added")
    cx: float | None = Field(default=4000, ge=0, description="Commissioning cost per strategy")
    plat: float | None = Field(default=1.5, ge=0, description="Platform fee per m² per year")
    tar: float | None = Field(default=5000, ge=0, description="Tariff / integration one-off")
    esc: float | None = Field(default=5, ge=-50, le=100, description="Energy price escalation % per year")
    disc: float | None = Field(default=10, ge=0, le=100, description="Discount rate %")
    yrs: float | None = Field(default=10, ge=1, le=25)
    grid: float | None = Field(default=0.208, ge=0, description="kg CO2e per kWh electricity")
    gas_co2: float | None = Field(default=0.183, ge=0, description="kg CO2e per kWh gas")


class FinancialAssumptionsOut(FinancialAssumptionsIn):
    model_config = ConfigDict(from_attributes=True)

    updated_at: datetime | None = None


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    start_date: date | None = None
    end_date: date | None = None
    assumptions: FinancialAssumptionsIn | None = None

    @model_validator(mode="after")
    def _dates(self) -> ProjectCreate:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date is before start_date")
        return self


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: Literal["active", "completed", "archived"] | None = None
    start_date: date | None = None
    end_date: date | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    building_id: uuid.UUID
    name: str
    description: str | None = None
    status: str
    is_default: bool
    start_date: date | None = None
    end_date: date | None = None
    created_at: datetime
    updated_at: datetime
    assumptions: FinancialAssumptionsOut | None = None
