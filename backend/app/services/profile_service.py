"""Building profile: site settings, the server-side fillSite (manual text fills the fields the user has not edited),
the input panel status chips (updateChips), and the bill tables derived from the bill text."""
from __future__ import annotations

import copy
import re
from typing import Any

from sqlalchemy.orm import Session

from ..document_processing.bills import parse_bills, parse_gas, parse_water
from ..document_processing.manual import apply_site_suggestions, parse_manual
from ..engines.core.features import feature
from ..engines.energy import energy_source
from ..engines.jsutil import Fmt, isfin, jsround
from ..engines.patterns import FEAT
from ..models import Building, BuildingProfile
from ..repositories import BillRepository
from ..schemas.common import Chip
from ..schemas.documents import BillRowOut, UtilityBills
from ..schemas.profile import DESCRIPTIVE_FIELDS, SITE_FORM_FIELDS, EnergyNote, ProfileOut, ProfileState, ProfileUpdate
from .engine_inputs import site_dict, write_site

TEXT_FIELD = {"electricity": "bill_text", "gas": "gas_text", "water": "water_text"}


def new_profile(name: str) -> BuildingProfile:
    return BuildingProfile(site_name=name, currency="£|en-GB", gas_heat=80, user_fields=[], nabers_on=True, nabers_type="75",
                           nabers_ref=75, manual_text="", manual_name="", bill_text="", gas_text="", water_text="")


def refill(p: BuildingProfile) -> dict[str, str]:
    """fillSite: update the non-edited fields from the manual. Returns the field source tags."""
    site = site_dict(p)
    tags = apply_site_suggestions(site, p.manual_text or "", set(p.user_fields or []), p.manual_name or "")
    write_site(p, site)
    return tags


def field_tags(p: BuildingProfile) -> dict[str, str]:
    return apply_site_suggestions(copy.deepcopy(site_dict(p)), p.manual_text or "", set(p.user_fields or []),
                                  p.manual_name or "")


# ---------------------------------------------------------------- bills

def _f(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and isfin(v) else None


def _parse(utility: str, text: str) -> dict:
    return {"electricity": parse_bills, "gas": parse_gas, "water": parse_water}[utility](text or "")


def _month_key(m: str) -> str:
    from ..document_processing.dates import month_key
    return month_key(m) or str(m or "").strip()


def sync_bills(db: Session, b: Building, utilities: tuple[str, ...] = ("electricity", "gas", "water"),
               sources: dict[str, dict[str, dict]] | None = None) -> None:
    """Replace the bill rows from the profile text. sources[utility][period] = {document_id, raw_value, raw_unit,
    notes} for periods read from an upload just now; other periods keep the source they had."""
    repo = BillRepository(db)
    for utility in utilities:
        old = {r.period: r for r in repo.list(b.id, utility)}
        src = (sources or {}).get(utility, {})
        rows, seen = [], set()
        for r in _parse(utility, getattr(b.profile, TEXT_FIELD[utility]))["rows"]:
            period = str(r.get("month") or "")[:40]
            if period in seen:
                continue
            seen.add(period)
            prev = old.get(period)
            s = src.get(period) or src.get(_month_key(period)) or {}
            row: dict[str, Any] = {"period": period, "cost": _f(r.get("cost")),
                                   "source_document_id": s.get("document_id") or (prev.source_document_id if prev else None),
                                   "notes": s.get("notes") if s else (prev.notes if prev else None)}
            if utility == "electricity":
                row.update(kwh=_f(r.get("kwh")), peak_kw=_f(r.get("kw")), peak_kva=_f(r.get("kva")),
                           power_factor=_f(r.get("pf")))
            else:
                raw = s.get("raw_value") if s else (prev.raw_value if prev else None)
                unit = s.get("raw_unit") if s else (prev.raw_unit if prev else None)
                row.update(raw_value=_f(raw), raw_unit=(str(unit)[:20] if unit else None))
                row["kwh" if utility == "gas" else "kl"] = _f(r.get("kwh" if utility == "gas" else "kl"))
            rows.append(row)
        repo.replace(b.id, utility, rows)


def bill_checks(utility: str, text: str) -> tuple[str, list[str], list[str]]:
    """(parse error, duplicate periods, missing months between the first and last bill)."""
    res = _parse(utility, text)
    keys = [_month_key(str(r.get("month") or "")) for r in res["rows"]]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    ym = sorted({k for k in keys if re.match(r"^\d{4}-\d{2}$", k)})
    missing: list[str] = []
    if len(ym) >= 2:
        y, m = map(int, ym[0].split("-"))
        end = ym[-1]
        while f"{y:04d}-{m:02d}" < end:
            k = f"{y:04d}-{m:02d}"
            if k not in ym:
                missing.append(k)
            m += 1
            if m > 12:
                y, m = y + 1, 1
    return res["err"] if (text or "").strip() else "", dup, missing


def utility_bills(db: Session, b: Building, utility: str) -> UtilityBills:
    text = getattr(b.profile, TEXT_FIELD[utility]) or ""
    err, dup, missing = bill_checks(utility, text)
    warnings = []
    if dup:
        warnings.append(f"Duplicate periods in the {utility} bills: {', '.join(dup)}. Only the first of each is used.")
    if missing:
        warnings.append(f"Missing months in the {utility} bills: {', '.join(missing)}.")
    rows = [BillRowOut.model_validate(r) for r in BillRepository(db).list(b.id, utility)]
    keys = {_month_key(r.period) for r in rows}
    return UtilityBills(rows=rows, text=text, error=err, warnings=warnings, duplicate_periods=dup, missing_months=missing,
                        months=len(keys), measured_months=len({_month_key(r.period) for r in rows if r.source_document_id}),
                        complete_year=len(keys) >= 12 and not missing)


# ---------------------------------------------------------------- updates and state

def update(db: Session, b: Building, upd: ProfileUpdate) -> dict[str, Any]:
    """Apply a partial update. Returns the changed fields {field: [old, new]} for the audit log (texts by length)."""
    p = b.profile
    data = upd.model_dump(exclude_unset=True, exclude={"mark_user"})
    user = set(p.user_fields or [])
    if "user_fields" in data:
        user = {f for f in (data.pop("user_fields") or []) if f in SITE_FORM_FIELDS}
    changes: dict[str, Any] = {}
    for k, v in data.items():
        if k in ("energy_sources", "hvac_system_types"):
            v = [str(x).strip()[:80] for x in (v or []) if str(x).strip()]
        attr = "site_name" if k == "name" else k
        old = getattr(p, attr)
        if old != v:
            changes[k] = [len(old or ""), len(v or "")] if k.endswith("_text") else [old, v]
        setattr(p, attr, v)
        if k in SITE_FORM_FIELDS and upd.mark_user:
            user.add(k)
    p.user_fields = sorted(user)
    refill(p)
    if p.site_name and p.site_name != b.name:
        b.name = p.site_name[:200]
    if {"bill_text", "gas_text", "water_text", "manual_text"} & data.keys():
        b.banner = None
    touched = tuple(u for u, f in TEXT_FIELD.items() if f in data)
    if touched:
        sync_bills(db, b, touched)
    return changes


FACT_FIELDS = {"address", "building_type", "floors", "occupancy", "energy_sources", "hvac_system_types", "bms_platform",
               "control_systems", "floor_area", "operating_hours"}


def fact_update(field: str, value: str, numeric: float | None, unit: str | None) -> ProfileUpdate:
    """The profile update a confirmed fact makes. Raises ValueError when the value cannot be used as stated."""
    if field in ("energy_sources", "hvac_system_types"):
        return ProfileUpdate(**{field: [x.strip() for x in re.split(r",|;|/|\band\b", value) if x.strip()]})
    if field == "floors":
        n = numeric if numeric is not None else next((float(m) for m in re.findall(r"\d+", value)), None)
        if n is None:
            raise ValueError("No number of floors in the value")
        return ProfileUpdate(floors=int(n))
    if field == "floor_area":
        u = (unit or "").lower().replace("²", "2").replace(" ", "")
        if u not in ("", "m2", "sqm", "sq.m"):
            raise ValueError(f"Floor area is stated in {unit}; enter it in m² on the site form")
        if numeric is None:
            raise ValueError("No floor area number in the value")
        return ProfileUpdate(area=numeric)
    if field == "operating_hours":
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hrs?|hours)\s*(?:/|per)\s*(?:wk|week)", value, re.I)
        if not m:
            raise ValueError("Operating hours are not stated as hours per week; enter them on the site form")
        return ProfileUpdate(hours=float(m.group(1)))
    return ProfileUpdate(**{field: value[:300]})


def state(p: BuildingProfile, no_capex: bool = True) -> ProfileState:
    cur = p.currency or "£|en-GB"
    F = Fmt(cur)
    es = energy_source(p.bill_text or "", p.manual_text or "", p.area, F)
    if es["src"] == "bills":
        bill = Chip(text=f"{len(es['rows'])} months", tone="ok")
        note = EnergyNote(src="bills", months=len(es["rows"]))
    elif es["src"] == "manual":
        E = es["E"]
        bill = Chip(text="From manual", tone="warn")
        note = EnergyNote(src="manual", months=len(es["rows"]), kwh=jsround(E["kwh"]) if isfin(E.get("kwh")) else None,
                          cost=jsround(E["cost"]) if E.get("cost") else None, rate=E.get("rate") or None,
                          hvac=E.get("hvac") or None, flat=bool(E.get("flat")), kwh_quote=E.get("kwhQuote") or None)
    else:
        bill = Chip(text="Check bills" if (p.bill_text or "").strip() else "No energy data", tone="crit")
        note = EnergyNote(src="none", err=es["err"])

    def util(text: str, rows: list, label: str) -> Chip:
        t = (text or "").strip()
        if rows:
            return Chip(text=f"{len(rows)} months", tone="ok")
        return Chip(text=f"Check {label} bills", tone="crit") if t else Chip(text="None", tone="info")

    t = (p.manual_text or "").strip()
    M = parse_manual(t)
    found = sum(1 for k in ("area", "hoursWeek", "zoneSP", "contract", "deadband") if M.get(k) is not None)
    found += sum(1 for f in FEAT.values() if feature(t, f)["state"] != "absent")
    return ProfileState(
        bill=bill,
        gas=util(p.gas_text, parse_gas(p.gas_text or "")["rows"], "gas"),
        water=util(p.water_text, parse_water(p.water_text or "")["rows"], "water"),
        capex=Chip(text="No capex" if no_capex else "With capex", tone="ok" if no_capex else "info"),
        manual=Chip(text=f"{found} facts found" if t else "Empty", tone=("ok" if found >= 6 else "warn") if t else "crit"),
        energy=note,
        field_tags=field_tags(p),
        currency_symbol=cur.split("|")[0],
    )


def profile_out(p: BuildingProfile) -> ProfileOut:
    d = site_dict(p)
    d.pop("user_fields")
    d.update({k: getattr(p, k) for k in DESCRIPTIVE_FIELDS})
    return ProfileOut(**d, user_fields=list(p.user_fields or []), manual_name=p.manual_name or "",
                      manual_text=p.manual_text or "", bill_text=p.bill_text or "", gas_text=p.gas_text or "",
                      water_text=p.water_text or "")
