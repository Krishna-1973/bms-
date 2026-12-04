"""Static reference data: OEH strategies, AIRAH matrix, ASHRAE G36 workbook, constants and sample site."""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"


def _load(name: str) -> Any:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


@cache
def constants() -> dict:
    return _load("constants.json")


@cache
def default_wb() -> dict:
    return _load("default_wb.json")


@cache
def g36() -> dict:
    return _load("g36.json")


@cache
def sample_site() -> dict:
    return _load("sample_site.json")


@cache
def brand() -> dict:
    return _load("brand.json")


def C(key: str) -> Any:
    return constants()[key]


LAYERS: list[dict] = C("LAYERS")
LAY: dict[str, dict] = {l["k"]: l for l in LAYERS}
DOMAINS: list[str] = C("DOMAINS")
SUBMAP: dict[str, str] = C("SUBMAP")
ROLEW: dict[str, float] = C("ROLEW")
REQ_CTRL: list[str] = C("REQ_CTRL")
REQ_MGMT: list[str] = C("REQ_MGMT")
SAFETY_TAGS: list[str] = C("SAFETY_TAGS")
STV: list = C("STV")
STNAME: list[str] = C("STNAME")
STATUS: dict[str, str] = C("STATUS")
ACH: dict[str, float] = C("ACH")
BASES: dict[str, dict] = C("BASES")
AIRAH2G36: dict[str, str] = C("AIRAH2G36")
G36ZONE_EQ: list[str] = C("G36ZONE_EQ")
NABERS_TYPES: list[dict] = C("NABERS_TYPES")
CURRENCIES: list[dict] = C("CURRENCIES")
FINANCE_DEFAULTS: dict = C("FINANCE_DEFAULTS")


def nabers_label(value: str | None) -> str:
    for t in NABERS_TYPES:
        if t["value"] == str(value):
            return t["label"]
    return NABERS_TYPES[0]["label"]
