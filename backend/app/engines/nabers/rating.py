"""Indicative NABERS Energy star estimate. Indicative, not an official NABERS rating."""
from __future__ import annotations

import math
from typing import Any

from ..jsutil import NAN, jmax, num


def nab_stars(kwhe: float, area: float, ref: float) -> float:
    if not (area > 0) or not (ref > 0) or not (kwhe >= 0):
        return NAN
    x = kwhe / area / ref
    return max(0.0, min(6.0, math.floor((5 - 2 * (x - 1)) * 2) / 2))


def nabers(R: dict, F: dict, enabled: bool, ref_value: Any, type_label: str) -> dict | None:
    if not enabled:
        return None
    ref = num(ref_value)
    A = F["A"]
    gw = A["gasCo2"] / A["grid"] if A["grid"] > 0 else 0.9
    before = R["annual"] + R["gas"]["annual"] * gw
    after = jmax(0, R["annual"] - F["stratK"]) + jmax(0, R["gas"]["annual"] - (F.get("stratG") or 0)) * gw
    area = R["S"]["area"]
    return {"ref": ref, "type": type_label, "area": area, "gw": gw,
            "beforeI": before / area if area > 0 else NAN, "afterI": after / area if area > 0 else NAN,
            "b": nab_stars(before, area, ref), "a": nab_stars(after, area, ref)}
