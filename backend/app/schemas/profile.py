from __future__ import annotations

from pydantic import BaseModel, Field

from .common import Chip

SITE_FORM_FIELDS = ("name", "currency", "area", "hours", "bench", "hvac", "dem", "rate", "gas_heat", "gas_rate", "tower_w",
                    "wat_rate")
CURRENCIES = ("£|en-GB", "₹|en-IN", "A$|en-AU", "$|en-US", "€|de-DE")


class SiteFields(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    currency: str = "£|en-GB"
    area: float | None = Field(default=None, ge=0)
    hours: float | None = Field(default=None, ge=0, le=168)
    bench: float | None = Field(default=None, ge=0)
    hvac: float | None = Field(default=None, ge=0, le=100)
    dem: float | None = Field(default=None, ge=0)
    rate: float | None = Field(default=None, ge=0)
    gas_heat: float | None = Field(default=80, ge=0, le=100)
    gas_rate: float | None = Field(default=None, ge=0)
    tower_w: float | None = Field(default=None, ge=0, le=100)
    wat_rate: float | None = Field(default=None, ge=0)
    nabers_on: bool = True
    nabers_type: str = "75"
    nabers_ref: float | None = Field(default=75, ge=0)


class DescriptiveFields(BaseModel):
    """Descriptive building facts for the reports. Not engine inputs: changing them never makes a run stale."""
    address: str | None = Field(default=None, max_length=300)
    building_type: str | None = Field(default=None, max_length=80)
    floors: int | None = Field(default=None, ge=0, le=500)
    occupancy: str | None = Field(default=None, max_length=200)
    energy_sources: list[str] | None = Field(default=None, max_length=12)
    hvac_system_types: list[str] | None = Field(default=None, max_length=20)
    bms_platform: str | None = Field(default=None, max_length=120)
    control_systems: str | None = Field(default=None, max_length=300)


DESCRIPTIVE_FIELDS = tuple(DescriptiveFields.model_fields)


class ProfileOut(SiteFields, DescriptiveFields):
    user_fields: list[str] = []
    manual_name: str = ""
    manual_text: str = ""
    bill_text: str = ""
    gas_text: str = ""
    water_text: str = ""


class ProfileUpdate(DescriptiveFields):
    """Partial update. Site form fields sent here count as edited by the user (unless mark_user is false), so a later
    manual no longer overwrites them. Saving bill text re-parses it into the bill tables in the same transaction."""
    name: str | None = Field(default=None, max_length=200)
    currency: str | None = None
    area: float | None = Field(default=None, ge=0)
    hours: float | None = Field(default=None, ge=0, le=168)
    bench: float | None = Field(default=None, ge=0)
    hvac: float | None = Field(default=None, ge=0, le=100)
    dem: float | None = Field(default=None, ge=0)
    rate: float | None = Field(default=None, ge=0)
    gas_heat: float | None = Field(default=None, ge=0, le=100)
    gas_rate: float | None = Field(default=None, ge=0)
    tower_w: float | None = Field(default=None, ge=0, le=100)
    wat_rate: float | None = Field(default=None, ge=0)
    nabers_on: bool | None = None
    nabers_type: str | None = Field(default=None, max_length=8)
    nabers_ref: float | None = Field(default=None, ge=0)
    manual_text: str | None = Field(default=None, max_length=2_000_000)
    manual_name: str | None = Field(default=None, max_length=300)
    bill_text: str | None = Field(default=None, max_length=500_000)
    gas_text: str | None = Field(default=None, max_length=500_000)
    water_text: str | None = Field(default=None, max_length=500_000)
    user_fields: list[str] | None = None
    mark_user: bool = True


class EnergyNote(BaseModel):
    src: str
    months: int = 0
    kwh: float | None = None
    cost: float | None = None
    rate: float | None = None
    hvac: float | None = None
    flat: bool = False
    kwh_quote: str | None = None
    err: str = ""


class ProfileState(BaseModel):
    """Status chips and site-field source tags the input panel shows (updateChips / fillSite)."""
    bill: Chip
    gas: Chip
    water: Chip
    capex: Chip
    manual: Chip
    energy: EnergyNote
    field_tags: dict[str, str]
    currency_symbol: str
