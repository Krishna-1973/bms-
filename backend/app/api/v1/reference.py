from __future__ import annotations

from fastapi import APIRouter

from ...core.config import get_settings
from ...engines import reference as ref
from ...reports.render import pdf_available, pdf_engine
from ...schemas.common import framework
from ...services import catalogue_service

router = APIRouter(prefix="/reference", tags=["reference"])


def _common() -> dict:
    d, g = ref.default_wb(), ref.g36()
    return {
        "layers": ref.LAYERS,
        "domains": ref.DOMAINS,
        "stname": ref.STNAME,
        "status": ref.STATUS,
        "ach": ref.ACH,
        "nabers_types": ref.NABERS_TYPES,
        "currencies": ref.CURRENCIES,
        "finance_defaults": ref.FINANCE_DEFAULTS,
        "brand": ref.brand(),
        "bases": ref.BASES,
        "catalogue_version": catalogue_service.catalogue_version(),
        "demo_enabled": get_settings().enable_demo,
        "pdf_available": pdf_available(),
        "pdf_engine": pdf_engine(),
        "counts": {"S": len(d["S"]), "P": len(d["P"]), "L": len(d["L"]), "C": len(d["C"]), "g36P": len(g["P"]),
                   "g36C": len(g["C"])},
    }


@router.get("", summary="Constants for rendering (layers, statuses, currencies, defaults, brand)")
def reference():
    return _common()


@router.get("/{framework_slug}", summary="Constants plus the method text of one framework")
def reference_framework(framework_slug: str):
    fw = framework(framework_slug)
    return {**_common(), "basis": fw, "base": ref.BASES[fw]}
