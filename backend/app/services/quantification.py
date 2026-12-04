"""How far the run's savings and costs can be stated. Without bills or manual energy figures the engine's savings are 0
because there is no baseline, not because there is nothing to save: they are reported as NOT QUANTIFIED, never as zero.
Labels only; no number is changed."""
from __future__ import annotations

from typing import Any

NOT_QUANTIFIED = "NOT QUANTIFIED"
TARIFF_NEEDED = "TARIFF NEEDED"


def tariff_known(R: dict, E: dict | None) -> bool:
    """True when the money figures rest on a real tariff: the Cost column of bills, energy figures with a cost from the
    manual, or a rate the user entered. A blank rate is missing (never a built-in 8 — D15), so spend, savings, NPV and
    the forecast must not be shown as money. Without the evidence block the run is taken as priced (no way to tell)."""
    c = R.get("costSrc") or {}
    if c.get("bills") or c.get("manual"):
        return True
    if E is None:
        return True  # no evidence block: cannot tell
    site = E.get("site") or []
    rate_rows = [r for r in site if r.get("input") == "Energy rate"]
    if not rate_rows:
        return True  # cannot tell
    return rate_rows[0].get("class") in ("entered", "verified", "inferred", "stated")


def _fin(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v not in (float("inf"), float("-inf"))


def basis(R: dict, E: dict | None = None) -> dict:
    """{status, label, reason, quantified, priced} for the electricity savings of a run.

    status: measured (12-month or partial utility bills), derived (annual figures from the manual),
    not_quantified (no energy baseline). priced: the money figures rest on a real tariff (see tariff_known)."""
    out = _basis(R)
    out["priced"] = bool(out["quantified"]) and tariff_known(R, E)
    out["tariff_reason"] = ("" if out["priced"] or not out["quantified"] else
                            "The electricity tariff (rate and demand charges) has not been supplied, so spend, savings, "
                            "payback, NPV and the forecast cannot be stated in money. Energy (kWh) and carbon figures "
                            "are unaffected. Upload bills that show cost, or enter the tariff in Site settings.")
    return out


def _basis(R: dict) -> dict:
    src = R.get("billSrc") or "none"
    months = len(R.get("rows") or [])
    if src == "bills":
        partial = months < 12
        return {"status": "measured", "quantified": True, "months": months,
                "label": f"Measured: {months} month(s) of utility bills" + (" (annualised)" if partial else ""),
                "reason": "Savings are calculated on the bill baseline" +
                          (f"; only {months} months are available, so they are scaled to a year." if partial else ".")}
    if src == "manual":
        return {"status": "derived", "quantified": True, "months": months,
                "label": "Derived: annual energy figures read from the building manual",
                "reason": "No utility bills; the manual's annual figures are used" +
                          (" and spread evenly over 12 months." if R.get("flat") else ".")}
    return {"status": "not_quantified", "quantified": False, "months": 0, "label": NOT_QUANTIFIED,
            "reason": "No electricity bills and no annual energy figures in the manual: there is no baseline, so savings, "
                      "costs, payback and carbon cannot be quantified. Upload 12 months of bills."}


def money(v: Any, fmt, quantified: bool) -> str:  # type: ignore[no-untyped-def]
    """A formatted amount, or NOT QUANTIFIED when there is no baseline or the value is not finite."""
    if not quantified or not _fin(v):
        return NOT_QUANTIFIED
    return fmt(v)


def utility_basis(R: dict) -> dict[str, dict]:
    """Gas and water: measured when bills exist, otherwise not quantified (never zero)."""
    out = {}
    for k, key in (("gas", "gas"), ("water", "water")):
        g = R.get(key) or {}
        months = int(g.get("months") or 0)
        out[k] = {"status": "measured" if months else "not_quantified", "months": months,
                  "label": f"Measured: {months} month(s) of {k} bills" if months else NOT_QUANTIFIED}
    return out
