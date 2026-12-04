"""Facts a consolidated electricity report states about itself: site address, meter, period, peak demand and when it
happened, base load, weekday/weekend use, highest and lowest month, and gaps in the readings.

Read from the report's own wording and tables, never calculated or guessed: a fact the text does not state is left out.
The numbers the analysis uses (monthly kWh, peak kW) still come from `bills.parse_bills`; this only adds what the report
says around them, so the reports can show it with its source."""
from __future__ import annotations

import re
from typing import Any

_NUM = r"[\d,]+(?:\.\d+)?"
_MON = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"


def _n(s: str) -> float:
    return float(s.replace(",", ""))


def _clean(t: str) -> str:
    return re.sub(r"[ \t\u00a0]+", " ", t or "")


def energy_report_facts(text: str) -> dict[str, Any]:
    """{key: value} of the facts found, plus "rows": the labelled facts for display as (label, value) pairs.

    Empty dict when the text is not a consolidated electricity report with a header."""
    t = _clean(text)
    out: dict[str, Any] = {}

    m = re.search(r"^(?P<addr>\d[^\n(·]{3,80}?)\s*\((?P<bid>[A-Z]{2,}\d+)\)\s*·\s*Meter\s+(?P<meter>\S+)"
                  r"(?:\s*\(ID\s*(?P<mid>\d+)\))?\s*·\s*(?P<period>[^\n]+)", t, re.M)
    if m:
        out["address"] = m["addr"].strip()
        out["building_id"] = m["bid"]
        out["meter"] = m["meter"]
        if m["mid"]:
            out["meter_id"] = m["mid"]
        out["period"] = m["period"].strip()
    else:
        m = re.search(r"^(?P<addr>\d+[A-Za-z]?\s+[A-Z][A-Za-z' -]{2,40}\s(?:Street|St|Road|Rd|Avenue|Ave|Place|Lane|Parade|Highway))\b"
                      r"[^\n]*Electricity", t, re.M)
        if m:
            out["address"] = m["addr"].strip()

    # headline cards and the "Total / year" row of the monthly table
    m = re.search(rf"^Total\s*/\s*year\s+({_NUM})\s+(\d+)\s+({_NUM})\s+({_NUM})\s+({_NUM})\s+({_NUM})\s+(\d{{1,2}}\s+{_MON})\s+"
                  rf"(\d{{1,2}}:\d{{2}})\s+({_NUM})\s+(\d+)%\s+(\d+)%", t, re.M)
    if m:
        out.update(annual_kwh=_n(m[1]), days=int(m[2]), avg_daily_kwh=_n(m[3]), weekday_kwh=_n(m[4]), weekend_kwh=_n(m[5]),
                   peak_kw=_n(m[6]), peak_day=m[7], peak_time=m[8], base_kw=_n(m[9]), load_factor=int(m[10]) / 100,
                   business_hours_share=int(m[11]) / 100)
    else:
        m = re.search(rf"Total\s*/\s*year\s+({_NUM})", t, re.I)
        if m:
            out["annual_kwh"] = _n(m[1])
        m = re.search(rf"({_NUM})\s*kW\s*\n?\s*Peak demand\s*·\s*([^\n]+)\n\s*(\d{{1,2}}:\d{{2}})", t)
        if m:
            out.update(peak_kw=_n(m[1]), peak_day=m[2].strip(), peak_time=m[3])
        m = re.search(rf"({_NUM})\s*kW\s*\n?\s*Base load", t)
        if m:
            out["base_kw"] = _n(m[1])
    m = re.search(r"Peak demand\s*·\s*(\d{1,2}\s+" + _MON + r"\s+\d{4})", t)
    if m:
        out["peak_date"] = m[1]
    m = re.search(r"base load[^.]*?\(\s*(\d+)% of the total\)", t, re.I | re.S)
    if m:
        out["base_share"] = int(m[1]) / 100
    m = re.search(r"\((\d+)% of a weekday\)", t)
    if m:
        out["weekend_vs_weekday"] = int(m[1]) / 100
    elif out.get("weekday_kwh") and out.get("weekend_kwh"):
        out["weekend_vs_weekday"] = round(out["weekend_kwh"] / out["weekday_kwh"], 2)

    rows = [(mm[1], _n(mm[2])) for mm in re.finditer(rf"^({_MON}\s+\d{{4}})\s+({_NUM})\s+\d+\s+{_NUM}\s", t, re.M)]
    if rows:
        hi, lo = max(rows, key=lambda r: r[1]), min(rows, key=lambda r: r[1])
        out.update(month_high=hi[0], month_high_kwh=hi[1], month_low=lo[0], month_low_kwh=lo[1], months=len(rows))

    m = re.search(r"Missing data:\s*([^\n]+(?:\n(?!•)[^\n]+)*)", t)
    if m:
        gap = " ".join(m[1].split())
        dates = re.findall(r"\d{1,2}\s+" + _MON + r"\s+\d{4}", gap)
        est = re.search(r"estimated\s*~?\s*(" + _NUM + r")\s*kWh", " ".join(t.split()))
        out["gap"] = {"text": gap.split(". Totals")[0].rstrip("."), "dates": dates,
                      "estimated_kwh": _n(est[1]) if est else None}
    if re.search(r"No\s+tariff\s+data\s+was\s+supplied", t, re.I):
        out["tariff_stated_absent"] = True
    return out


def display_rows(facts: dict[str, Any], currency_note: str = "") -> list[tuple[str, str, str]]:
    """(label, value, note) rows for the reports, in the order a reader looks for them. Only facts that were found."""
    f = facts or {}
    rows: list[tuple[str, str, str]] = []

    def k(n: float, d: int = 0) -> str:
        return f"{n:,.{d}f}"

    if f.get("address"):
        rows.append(("Address", f["address"], "electricity report"))
    if f.get("meter"):
        rows.append(("Meter", f["meter"] + (f" (ID {f['meter_id']})" if f.get("meter_id") else ""), "electricity report"))
    if f.get("period"):
        rows.append(("Data period", f["period"].replace(" – ", " to "), "electricity report"))
    if f.get("avg_daily_kwh"):
        rows.append(("Average daily use", f"{k(f['avg_daily_kwh'])} kWh", "electricity report"))
    if f.get("peak_kw"):
        yr = f.get("peak_date", "")[-4:] if f.get("peak_date") else ""
        rows.append(("Peak demand", f"{k(f['peak_kw'], 1)} kW" + (f", {f['peak_day']}{' ' + yr if yr else ''}{' at ' + f['peak_time'] if f.get('peak_time') else ''}" if f.get("peak_day") else ""),
                     "highest 15-minute interval × 4"))
    if f.get("base_kw"):
        share = f" (about {round(f['base_share'] * 100)}% of annual energy)" if f.get("base_share") else ""
        rows.append(("Base load", f"{k(f['base_kw'])} kW{share}", "5th-percentile demand"))
    if f.get("weekend_vs_weekday"):
        rows.append(("Weekend use", f"{round(f['weekend_vs_weekday'] * 100)}% of weekday use", "electricity report"))
    if f.get("month_high"):
        rows.append(("Highest / lowest month", f"{f['month_high']} {k(f['month_high_kwh'])} kWh / "
                     f"{f['month_low']} {k(f['month_low_kwh'])} kWh", "electricity report"))
    g = f.get("gap")
    if g:
        d = g.get("dates") or []
        est = f"; about {k(g['estimated_kwh'])} kWh estimated missing" if g.get("estimated_kwh") else ""
        days = (re.sub(r"\s+\d{4}$", "", d[0]) + (" and " + d[1] if len(d) > 1 else "")) if d else g["text"]
        rows.append(("Data gap", days + est, "measured values only; the gap is not filled"))
    if f.get("meter") or f.get("peak_kw"):
        rows.append(("Meter coverage", "To confirm: which loads this meter supplies (whole building, a switchboard or "
                     "tenant power). A peak of " + (k(f["peak_kw"]) + " kW" if f.get("peak_kw") else "this size") +
                     " is low for a commercial tower.", "not stated in the report"))
    return rows
