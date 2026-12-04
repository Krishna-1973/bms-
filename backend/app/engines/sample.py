"""The Citadines Trafalgar Square sample site as engine inputs (what the original app loaded on boot)."""
from __future__ import annotations

import copy
from datetime import datetime

from ..document_processing.manual import apply_site_suggestions
from . import reference as ref
from .airah import default_workbook, fresh_status


def sample_site_settings() -> tuple[dict, dict[str, str]]:
    """Sample site settings after the manual has filled the non-edited fields. Returns (site, source tags)."""
    s = ref.sample_site()
    site = copy.deepcopy(s["site"])
    tags = apply_site_suggestions(site, s["manual"], set(), s.get("manual_name") or "")
    site["user_fields"] = []
    return site, tags


def sample_input(basis: str = "AIRAH", ts: datetime | None = None) -> dict:
    s = ref.sample_site()
    site, _ = sample_site_settings()
    wb = default_workbook(basis)
    return {
        "basis": basis,
        "wb": wb,
        "st": fresh_status(basis, wb),
        "cst": {},
        "site": site,
        "texts": {"bills": s["bills_csv"], "gas": "", "water": "", "manual": s["manual"]},
        "finance": dict(ref.FINANCE_DEFAULTS),
        "nabers": {"on": site.get("nabers_on", True), "type": site.get("nabers_type", "75"), "ref": site.get("nabers_ref", 75)},
        "ts": ts or datetime.now(),
    }
