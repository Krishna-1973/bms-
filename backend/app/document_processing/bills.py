"""Utility bill parsing: CSV / pasted tables and text extracted from PDF bills (electricity, gas, water)."""
from __future__ import annotations

import html
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ..engines.jsutil import NAN, Fmt, isfin, jsstr, num, rx, search, test
from .dates import MONS, find_dates, js_date, midpoint, month_key, ym


def _lines(text: str) -> list[str]:
    return [l.strip() for l in re.split(r"\r?\n", str(text or "")) if l.strip()]


def _delim(header: str) -> str:
    if "\t" in header:
        return "\t"
    if ";" in header and "," not in header:
        return ";"
    return ","


def _cell(c: list[str], i: int) -> str | None:
    return c[i] if 0 <= i < len(c) else None


def _month_cell(c: list[str], i: int) -> str:
    if i < 0:
        return ""
    v = _cell(c, i)
    return "undefined" if v is None else str(v).strip()


def _find(hdr: list[str], *pats: str, exclude: tuple[int, ...] = ()) -> int:
    for i, h in enumerate(hdr):
        if i in exclude:
            continue
        if any(test(p, h, "") for p in pats):
            return i
    return -1


# ---------------------------------------------------------------- electricity CSV

_QTY = r"kwh|units|consum|energy"
_MONEY = r"rate|price|tariff|cost|charge|amount|value|\$|/|(?:^|[^a-z])per(?:[^a-z]|$)"
_TOU = r"peak|shoulder|day|night|tou|block|tier|step|controlled"


def _kwh_columns(hdr: list[str]) -> list[int]:
    """Consumption columns (D10): a 'total' column if there is one, else all time-of-use parts (summed), else the
    first. Columns priced per kWh (rates, costs, charges) are never consumption."""
    cons = [i for i, h in enumerate(hdr) if test(_QTY, h, "") and not test(_MONEY, h, "")]
    tot = [i for i in cons if test(r"total", hdr[i], "")]
    if tot:
        return tot[:1]
    if len(cons) > 1 and all(test(_TOU, hdr[i], "") for i in cons):
        return cons
    if cons:
        return cons[:1]
    iK = _find(hdr, _QTY)
    return [iK] if iK >= 0 else []


def _cost_column(hdr: list[str], exclude: list[int]) -> int:
    """The bill total (D10): 'total', 'amount', 'payable' or 'due' first, then 'cost', then any other charge."""
    cands = [i for i, h in enumerate(hdr) if i not in exclude and test(r"cost|amount|total|charge|value", h, "")
             and not test(r"rate|price|tariff|(?:^|[^a-z])per(?:[^a-z]|$)", h, "")]
    for pat in (r"total|amount|payable|due", r"cost"):
        for i in cands:
            if test(pat, hdr[i], ""):
                return i
    return cands[0] if cands else -1


def parse_bills(text: str) -> dict:
    lines = _lines(text)
    if len(lines) < 2:
        return {"rows": [], "err": "Need a header row and at least one month."}
    delim = _delim(lines[0])
    hdr = [h.strip().lower() for h in lines[0].split(delim)]
    iM = _find(hdr, r"month|period|date|bill")
    iKs = _kwh_columns(hdr)
    iKVA = _find(hdr, r"kva")
    iKW = next((i for i, h in enumerate(hdr) if i != iKVA and i not in iKs and not test(r"kwh", h, "")
                and not test(_MONEY, h, "") and test(r"^(peak[_ ]?)?kw$|peak|max.*demand|demand|md\b", h, "")), -1)
    iPF = _find(hdr, r"^pf$|power.?factor")
    iC = _cost_column(hdr, [iM, *iKs])
    if not iKs:
        return {"rows": [], "err": 'No kWh column found. Name one column "kWh".'}
    rows = []
    for l in lines[1:]:
        c = l.split(delim)
        parts = [num(_cell(c, i)) for i in iKs]
        kwh = sum(parts) if all(isfin(p) for p in parts) else NAN
        pf = num(_cell(c, iPF)) if iPF >= 0 else NAN
        kva = num(_cell(c, iKVA)) if iKVA >= 0 else NAN
        kw = num(_cell(c, iKW)) if iKW >= 0 else NAN
        if not isfin(kw) and isfin(kva):
            kw = kva * (pf if isfin(pf) else 0.95)
        row = {"month": _month_cell(c, iM), "kwh": kwh, "kw": kw,
               "pf": pf if isfin(pf) and 0 < pf <= 1 else NAN, "kva": kva,
               "cost": num(_cell(c, iC)) if iC >= 0 else NAN}
        if isfin(row["kwh"]) and row["kwh"] > 0:
            rows.append(row)
    return {"rows": rows, "err": "" if rows else "No valid rows."}


# ---------------------------------------------------------------- gas / water CSV

GASU: list[tuple[str, float]] = [
    (r"mmbtu", 293.071), (r"\bgj\b|gigajoule", 277.778), (r"\bmj\b|megajoule", 0.27778), (r"therm", 29.3071),
    (r"\bccf\b|\bhcf\b|100\s*cubic\s*f", 29.31), (r"\bscm\b|m3\b|m³|cubic\s*met|\bcu\.?\s*m\b|\bsm3\b", 10.55),
    (r"kwh", 1),
]
WATU: list[tuple[str, float]] = [
    (r"\bkl\b|kilo\s*lit(?:er|re)s?|kilolit", 1), (r"\bml\b(?=.*mega)|megalit(?:er|re)s?", 1000),
    (r"m3\b|m³|cubic\s*met(?:er|re)s?|\bcu\.?\s*m\b|\bcum\b", 1), (r"\bccf\b|\bhcf\b|100\s*cubic\s*f", 2.8317),
    (r"k\s*gal|thousand\s+gallons", 3.78541), (r"gal(?:lon)?s?\b", 0.00378541), (r"lit(?:er|re)s?\b|\bltrs?\b", 0.001),
]


def gas_factor(u: Any) -> float | None:
    for p, f in GASU:
        if test(p, u or ""):
            return f
    return None


def wat_factor(u: Any) -> float | None:
    for p, f in WATU:
        if test(p, u or ""):
            return f
    return None


def _parse_utility(text: str, qty_key: str, factor, qty_pat: str, no_col_err: str, empty_err: str) -> dict:
    lines = _lines(text)
    if len(lines) < 2:
        return {"rows": [], "err": "Need a header row and at least one month." if lines else ""}
    delim = _delim(lines[0])
    hdr = [h.strip().lower() for h in lines[0].split(delim)]
    iC = _find(hdr, r"cost|amount|total|charge|value|bill")
    iM = _find(hdr, r"month|period|date", exclude=(iC,))
    iK = -1
    for i, h in enumerate(hdr):
        if i != iC and i != iM and (factor(h) or test(qty_pat, h, "")):
            iK = i
            break
    if iK < 0:
        return {"rows": [], "err": no_col_err}
    f = factor(hdr[iK]) or 1
    rows = []
    for l in lines[1:]:
        c = l.split(delim)
        r = {"month": _month_cell(c, iM), qty_key: num(_cell(c, iK)) * f, "cost": num(_cell(c, iC)) if iC >= 0 else NAN}
        if isfin(r[qty_key]) and r[qty_key] > 0:
            rows.append(r)
    return {"rows": rows, "err": "" if rows else empty_err}


def parse_gas(text: str) -> dict:
    return _parse_utility(text, "kwh", gas_factor, r"units|consum|volume|gas|usage|used|energy",
                          'No gas consumption column found. Name one column e.g. "Gas_kWh", "Therms" or "SCM".',
                          "No valid gas rows.")


def parse_water(text: str) -> dict:
    return _parse_utility(text, "kl", wat_factor, r"units|consum|volume|water|usage|used|qty|quantity",
                          'No water use column found. Name one column e.g. "kL", "m3" or "Gallons".',
                          "No valid water rows.")


# ---------------------------------------------------------------- PDF bill text

_NUMRE = r"(?<![\d\/\-.:])(\d{1,3}(?:,\d{2,3})+|\d+)(\.\d+)?(?![\d\/\-:]|\.\d)"
_DATE_STRIP = re.compile(r"(\d{1,2}[\/\-.]\d{1,2}[\/\-.]\d{2,4})")


def num_after(T: str, pattern: str, win: int = 90, lo: float = float("-inf"), hi: float = float("inf"),
              skip: str | None = None) -> dict | None:
    for m in rx(pattern, "i").finditer(T):
        if skip and test(skip, T[max(0, m.start() - 30):m.start()]):
            continue
        w = T[m.end():m.end() + win]
        clean = _DATE_STRIP.sub(" ", w)
        for n in rx(_NUMRE, "").finditer(clean):
            v = num(n.group(0))
            if lo <= v <= hi:
                return {"v": v, "label": m.group(0), "ctx": (m.group(0) + w).lower()}
    return None


def _norm_spaces(T: str) -> str:
    return re.sub("[\u00a0\u2009\u202f]", " ", T)


_MONTH_ROW = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* (20\d{2}) (\d{1,3}(?:,\d{3})+|\d{3,7}) (2[89]|3[01])\b")
_MONTH_PEAK = re.compile(r" [\d,]+ [\d,]+ [\d,]+ ([\d.]+) \d{1,2} [A-Za-z]{3} \d{1,2}:\d{2}")  # matched at the row end
_TOTAL_ROW = re.compile(r"\bTotal\s*/?\s*year (\d{1,3}(?:,\d{3})+|\d{3,7})\b", re.I)


def parse_monthly_table(T: str) -> dict | None:
    """A consolidated report with one row per month ("Jul 2025 71,070 31 2,293 ... 162.0 04 Jul 14:15 ...").
    Returns {"rows": [...], "total": kWh stated on the 'Total / year' row or None}, or None when there are fewer than
    two month rows. Reads only the kWh, days and peak kW of each row; the 'Total / year' row is used as a check."""
    text = re.sub(r"\s+", " ", _norm_spaces(T))
    rows: dict[str, dict] = {}
    for m in _MONTH_ROW.finditer(text):
        mon = MONS.index(m.group(1).lower()) + 1
        key = f"{m.group(2)}-{mon:02d}"
        if key in rows:
            continue
        peak = _MONTH_PEAK.match(text, m.end())
        rows[key] = {"month": key, "kwh": num(m.group(3)), "kw": num(peak.group(1)) if peak else NAN,
                     "kva": NAN, "pf": NAN, "cost": NAN}
    if len(rows) < 2:
        return None
    tot = _TOTAL_ROW.search(text)
    return {"rows": [rows[k] for k in sorted(rows)], "total": num(tot.group(1)) if tot else None}


def parse_bill_text(T: str, fname: str = "") -> dict:
    T = _norm_spaces(T)
    r: dict[str, Any] = {"month": "", "kwh": NAN, "kw": NAN, "kva": NAN, "pf": NAN, "cost": NAN, "miss": []}
    pm = search(r"(bill(?:ing)?\s*(?:month|period|cycle)|for\s+the\s+month\s+of|consumption\s+period|period\s+of\s+(?:supply|consumption)|reading\s+period|supply\s+period|bill\s+for)[\s:\-]*([^\n]{0,70})(\n[^\n]{0,50})?", T)
    if pm:
        ds = find_dates(pm.group(2) + (pm.group(3) or ""))
        if len(ds) >= 2:
            r["month"] = ym(midpoint(ds[0], ds[1]))
        elif ds:
            r["month"] = ym(ds[0])
    if not r["month"]:
        rd = search(r"(?:previous|last|old)\s+(?:meter\s+)?reading\s+date[^\n]{0,40}", T)
        cd = search(r"(?:present|current|new)\s+(?:meter\s+)?reading\s+date[^\n]{0,40}", T)
        a = (find_dates(rd.group(0)) or [None])[0] if rd else None
        b = (find_dates(cd.group(0)) or [None])[0] if cd else None
        if a and b:
            r["month"] = ym(midpoint(a, b))
        elif b:
            r["month"] = ym(js_date(b.year, b.month - 1 - (1 if b.day < 10 else 0), 15))
    if not r["month"]:
        bd = search(r"(?:bill|invoice|issue)\s*date[^\n]{0,40}|date\s+of\s+(?:bill|issue)[^\n]{0,40}", T)
        d = (find_dates(bd.group(0)) or [None])[0] if bd else None
        if d:
            r["month"] = ym(js_date(d.year, d.month - 2, 15))
    if not r["month"]:
        d = (find_dates((fname or "").replace("_", " ")) or [None])[0]
        if d:
            r["month"] = ym(d)
    if not r["month"]:
        d = (find_dates(T) or [None])[0]
        if d:
            r["month"] = ym(d)
    # kWh
    k_labels = [
        r"total\s+(?:units|consumption|energy)(?:\s+(?:consumed|billed))?(?:\s*\(?\s*(?:kwh|units)\s*\)?)?",
        r"(?:net\s+)?(?:units?|kwh)\s+(?:consumed|billed)", r"billed\s+(?:units|kwh|energy)",
        r"(?:energy|electricity)\s+(?:consumed|consumption)(?:\s*\(?\s*kwh\s*\)?)?",
        r"consumption\s*\(?\s*(?:kwh|units)\s*\)?", r"kwh\s+(?:units|consumption)",
    ]
    for p in k_labels:
        h = num_after(T, p, lo=1, skip=r"rate|per|tariff|average|avg")
        if h:
            r["kwh"] = h["v"]
            break
    if not isfin(r["kwh"]):
        best = NAN
        for m in rx(r"(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?\s*(kwh|units)\b(?!\s*\/)", "i").finditer(T):
            c = T[max(0, m.start() - 50):m.start()].lower()
            if test(r"reading|previous|present|old|new|rate|per\s*$|@|slab|upto|up to|above|first|next", c, ""):
                continue
            v = num(m.group(1))
            if v > 0 and not (v < best):
                best = v
        r["kwh"] = best
    # demand
    dh = num_after(T, r"(?:recorded|actual|maximum|max\.?)\s*(?:recorded\s+)?demand(?:\s*\(?\s*(?:kva|kw)\s*\)?)?|\bM\.?D\.?\b(?!\s*charge)(?:\s*\(?\s*(?:kva|kw)\s*\)?)?|peak\s+demand(?:\s*\(?\s*(?:kva|kw)\s*\)?)?",
                   lo=0.5, hi=1e6, skip=r"contract|sanction|connected|billing|billed|charge")
    if dh:
        if test(r"kva", dh["ctx"][:len(dh["label"]) + 25], ""):
            r["kva"] = dh["v"]
        else:
            r["kw"] = dh["v"]
    # power factor
    ph = num_after(T, r"(?:avg\.?|average)?\s*power\s*factor|\bp\.\s?f\.?|\bpf\b", win=40, lo=0.3, hi=100,
                   skip=r"incentive|penalty|surcharge|rebate")
    if ph:
        v = ph["v"] / 100 if ph["v"] > 1 else ph["v"]
        if 0.3 <= v <= 1:
            r["pf"] = v
    # cost
    c_labels = [
        r"current\s+(?:month(?:'s)?\s+)?(?:bill|charges)(?:\s+amount)?", r"total\s+current\s+(?:charges|bill)",
        r"(?:net\s+)?bill\s+amount", r"net\s+amount(?:\s+payable)?", r"total\s+(?:bill|charges)(?:\s+amount)?",
        r"total\s+amount(?:\s+(?:payable|due))?", r"amount\s+(?:payable|due)", r"grand\s+total", r"total\s+payable",
    ]
    for p in c_labels:
        h = num_after(T, p, lo=1, skip=r"arrear|previous|last|rebate|after\s+due")
        if h:
            r["cost"] = h["v"]
            break
    if not r["month"]:
        r["miss"].append("month")
    if not isfin(r["kwh"]):
        r["miss"].append("kWh")
    if not isfin(r["cost"]):
        r["miss"].append("cost")
    # consumption history table (many bills list the last 6-12 months)
    hist: dict[str, float] = {}
    for m in rx(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s\-\/',.]*(20\d\d|\d{2})\b[^\d\n]{0,12}(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?(?![\d\/\-])", "i").finditer(T):
        y = 2000 + int(m.group(2)) if int(m.group(2)) < 100 else int(m.group(2))
        k = f"{y}-{MONS.index(m.group(1).lower()) + 1:02d}"
        v = num(m.group(3))
        if v >= 10 and k not in hist:
            hist[k] = v
    r["hist"] = hist if len(hist) >= 3 else None
    return r


_GAS_U = r"(kwh|therms?|scm|sm3|m3|m³|mmbtu|gj|ccf|hcf|cubic\s*met(?:er|re)s?|cu\.?\s*m)"
_WAT_U = r"(kl|kilo\s*lit(?:er|re)s?|kilolit(?:er|re)s?|m3|m³|cubic\s*met(?:er|re)s?|cu\.?\s*m|cum|ccf|hcf|k\s*gal|thousand\s+gallons|gallons?|gal|lit(?:er|re)s?|ltrs?)"


def _qty_candidates(T: str, label_pat: str, U: str, pre_skip: str, fallback_skip: str, pri_word: str) -> list[dict]:
    cands = []
    for m in rx(label_pat, "i").finditer(T):
        if test(pre_skip, T[max(0, m.start() - 25):m.start()]):
            continue
        w = _DATE_STRIP.sub(" ", T[m.end():m.end() + 90])
        n = search(r"(?<![\d\/\-.:])(\d{1,3}(?:,\d{2,3})+|\d+)(\.\d+)?(?![\d\/\-:])\s*" + U + "?", w)
        if not n:
            continue
        v = num(n.group(1) + (n.group(2) or ""))
        if not (v > 0):
            continue
        u = (n.group(3) or m.group(2) or "").lower()
        cands.append({"v": v, "u": u, "pri": 0 if pri_word in m.group(0).lower() else 1})
    if not cands:
        for m in rx(r"(\d{1,3}(?:,\d{2,3})+|\d+)(\.\d+)?\s*" + U + r"\b(?!\s*\/)", "i").finditer(T):
            c = T[max(0, m.start() - 50):m.start()].lower()
            if test(fallback_skip, c, ""):
                continue
            cands.append({"v": num(m.group(1) + (m.group(2) or "")), "u": m.group(3).lower(), "pri": 2})
    return cands


def parse_gas_text(T: str, fname: str = "") -> dict:
    T = _norm_spaces(T)
    base = parse_bill_text(T, fname)
    r: dict[str, Any] = {"month": base["month"], "cost": base["cost"], "kwh": NAN, "unit": "", "miss": []}
    lab = (r"(gas\s+(?:used|usage|consumption|consumed|supplied)|(?:total\s+)?(?:units?\s+)?consum(?:ption|ed)|units?\s+(?:consumed|billed|used)|energy\s+(?:used|consumed|supplied)|chargeable\s+(?:units|energy)|billed\s+(?:units|quantity|volume)|quantity|volume)\s*\(?\s*"
           + _GAS_U + r"?\s*\)?")
    cands = _qty_candidates(T, lab, _GAS_U, r"rate|per|tariff|average|avg|reading|previous|present",
                            r"reading|previous|present|old|new|rate|per\s*$|@|slab|upto|up to|calorific|cv\b|factor", "gas")
    kw = [c for c in cands if "kwh" in c["u"]]
    pool = sorted(kw if kw else cands, key=lambda c: (c["pri"], -c["v"]))
    if pool:
        best = pool[0]
        u = best["u"]
        if not u:
            u = "therms" if test(r"therm", T) else "scm" if test(r"\bscm\b|m3|m³", T) else "mmbtu" if test(r"mmbtu", T) else "kwh"
        f = gas_factor(u) or 1
        r["kwh"] = best["v"] * f
        r["unit"] = u
        r["raw"] = best["v"]
    if not r["month"]:
        r["miss"].append("month")
    if not isfin(r["kwh"]):
        r["miss"].append("consumption")
    if not isfin(r["cost"]):
        r["miss"].append("cost")
    return r


def parse_water_text(T: str, fname: str = "") -> dict:
    T = _norm_spaces(T)
    base = parse_bill_text(T, fname)
    r: dict[str, Any] = {"month": base["month"], "cost": base["cost"], "kl": NAN, "unit": "", "miss": []}
    lab = (r"(water\s+(?:used|usage|consumption|consumed|supplied)|(?:total\s+)?(?:units?\s+)?consum(?:ption|ed)|units?\s+(?:consumed|billed|used)|billed\s+(?:units|quantity|volume)|quantity|volume|usage)\s*\(?\s*(?:in\s+)?"
           + _WAT_U + r"?\s*\)?")
    cands = _qty_candidates(T, lab, _WAT_U, r"rate|per|tariff|average|avg|reading|previous|present|sewer|sewage",
                            r"reading|previous|present|old|new|rate|per\s*$|@|slab|upto|up to|first|next|above|tank|capacity", "water")
    pool = sorted(cands, key=lambda c: (c["pri"], -c["v"]))
    if pool:
        best = pool[0]
        u = best["u"]
        if not u:
            u = "kl" if test(r"\bkl\b|kilolit", T) else "gallons" if test(r"gallon", T) else "ccf" if test(r"\bccf\b|\bhcf\b", T) else "m3"
        r["kl"] = best["v"] * (wat_factor(u) or 1)
        r["unit"] = u
        r["raw"] = best["v"]
    if not r["month"]:
        r["miss"].append("month")
    if not isfin(r["kl"]):
        r["miss"].append("water use")
    if not isfin(r["cost"]):
        r["miss"].append("cost")
    return r


# ---------------------------------------------------------------- CSV writers and upload merging

def _fixed(v: float, d: int) -> str:
    if not isfin(v):
        return ""
    q = Decimal(v).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)
    return jsstr(float(q))


def bills_to_csv(rows_by_month: dict[str, dict]) -> str:
    ks = sorted(rows_by_month)
    out = ["Month,kWh,Peak_kW,Peak_kVA,PF,Cost"]
    for k in ks:
        r = rows_by_month[k]
        out.append(",".join([k] + [_fixed(r.get(x, NAN), 3) for x in ("kwh", "kw", "kva", "pf", "cost")]))
    return "\n".join(out)


def gas_to_csv(rows_by_month: dict[str, dict]) -> str:
    return "Month,Gas_kWh,Cost\n" + "\n".join(
        ",".join([k, _fixed(rows_by_month[k].get("kwh", NAN), 2), _fixed(rows_by_month[k].get("cost", NAN), 2)])
        for k in sorted(rows_by_month))


def water_to_csv(rows_by_month: dict[str, dict]) -> str:
    return "Month,Water_kL,Cost\n" + "\n".join(
        ",".join([k, _fixed(rows_by_month[k].get("kl", NAN), 2), _fixed(rows_by_month[k].get("cost", NAN), 2)])
        for k in sorted(rows_by_month))


def _key(r: dict) -> str:
    return month_key(r["month"]) or r["month"]


def merge_electricity(current: str, files: list[dict], sample_text: str, F: Fmt) -> dict:
    """Merge uploaded electricity bills into the current CSV text, as loadBillFiles did.

    Each file is {"name", "pdf": bool, "text": str, "pages": [str]}.
    """
    e = html.escape
    cur = (current or "").strip()
    is_sample = cur == sample_text.strip()
    csvs = [f for f in files if not f["pdf"]]
    pdfs = [f for f in files if f["pdf"]]
    keep = bool(cur) and not is_sample
    if not pdfs and len(csvs) == 1 and not keep:
        return {"text": (csvs[0]["text"] or "").strip(), "messages": [], "added": 0, "replaced": True,
                "toast": f"Loaded {csvs[0]['name']}"}
    # D11: several CSVs, or a CSV added to existing bills, are merged month by month (a later file wins a month).
    rows: dict[str, dict] = {}
    msgs: list[str] = []
    if keep:
        for r in parse_bills(cur)["rows"]:
            rows[_key(r)] = r
        if not rows:
            msgs.append("The existing bill text could not be read, so it was replaced by the uploaded bills.")
    csv_months = 0
    for f in csvs:
        p = parse_bills(f["text"])
        for r in p["rows"]:
            rows[_key(r)] = r
        csv_months += len(p["rows"])
        ks = sorted(_key(r) for r in p["rows"])
        msgs.append(f"<b>{e(f['name'])}</b>: {len(ks)} month{'s' if len(ks) != 1 else ''} ({ks[0]} to {ks[-1]})" if ks
                    else f"<b>{e(f['name'])}</b>: {e(p['err'] or 'no bill rows found')}")
    if not pdfs:
        return {"text": bills_to_csv(rows) if rows else current, "messages": msgs, "added": csv_months, "replaced": False,
                "toast": f"Loaded {csv_months} month{'s' if csv_months != 1 else ''} from {len(csvs)} file"
                         f"{'s' if len(csvs) > 1 else ''}; {len(rows)} months in the bill table"}
    msgs = []
    added = 0
    hist_all: dict[str, float] = {}
    for f in pdfs:
        pages = f.get("pages") or [f.get("text") or ""]
        allt = "\n".join(pages)
        if not re.sub(r"\s", "", allt):
            msgs.append(f"<b>{e(f['name'])}</b>: no text — scanned PDF, needs OCR")
            continue
        mt = parse_monthly_table(allt)
        if mt:
            for r in mt["rows"]:
                rows[r["month"]] = r
            added += len(mt["rows"])
            ks = [r["month"] for r in mt["rows"]]
            summed = sum(r["kwh"] for r in mt["rows"])
            msgs.append(f"<b>{e(f['name'])}</b>: {len(ks)} months from the monthly table ({ks[0]} to {ks[-1]})")
            if mt["total"] is not None and abs(summed - mt["total"]) > 0.005 * mt["total"]:
                msgs.append(f'<span style="color:var(--warn)">The months add to {F.fmt(summed)} kWh but the bill states '
                            f'{F.fmt(mt["total"])} kWh in total: check the table.</span>')
            continue
        bills = [parse_bill_text(allt, f["name"])]
        if len(pages) > 1:
            per = [b for b in (parse_bill_text(p, f["name"]) for p in pages) if b["month"] and isfin(b["kwh"])]
            if len(per) >= 2 and len({b["month"] for b in per}) == len(per):
                bills = per
        for b in bills:
            if b.get("hist"):
                for k, v in b["hist"].items():
                    hist_all.setdefault(k, v)
        for b in bills:
            if not b["month"] or not isfin(b["kwh"]):
                msgs.append(f"<b>{e(f['name'])}</b>: could not find {' and '.join(b['miss'])} — type it in below.")
                continue
            rows[b["month"]] = {"month": b["month"], "kwh": b["kwh"], "kw": b["kw"], "kva": b["kva"], "pf": b["pf"],
                                "cost": b["cost"]}
            added += 1
            bits = " · ".join(x for x in [
                F.fmt(b["kwh"]) + " kWh",
                F.fmt(b["kva"], 1) + " kVA" if isfin(b["kva"]) else F.fmt(b["kw"], 1) + " kW" if isfin(b["kw"]) else "",
                "PF " + f"{b['pf']:.2f}" if isfin(b["pf"]) else "",
                F.money(b["cost"]) if isfin(b["cost"]) else "",
            ] if x)
            warn = f' <span style="color:var(--warn)">(no {", ".join(b["miss"])} found)</span>' if b["miss"] else ""
            msgs.append(f"<b>{e(f['name'])}</b> → {b['month']}: {bits}{warn}")
    hn = 0
    for k, v in hist_all.items():
        if k not in rows:
            rows[k] = {"month": k, "kwh": v, "kw": NAN, "kva": NAN, "pf": NAN, "cost": NAN}
            hn += 1
    if hn:
        msgs.append(f"{hn} earlier month{'s' if hn > 1 else ''} added from the consumption history on the bill (kWh only).")
    text = bills_to_csv(rows) if rows else current
    if added:
        msgs.append("<i>Check the figures below against the bills before running.</i>")
    return {"text": text, "messages": msgs, "added": added, "replaced": False,
            "toast": f"Read {added} bill{'s' if added > 1 else ''} from PDF" if added else "No bill figures found in the PDF"}


def _merge_volume(current: str, files: list[dict], kind: str, F: Fmt) -> dict:
    e = html.escape
    gas = kind == "gas"
    parse_csv = parse_gas if gas else parse_water
    parse_txt = parse_gas_text if gas else parse_water_text
    qty = "kwh" if gas else "kl"
    rows: dict[str, dict] = {}
    cur = (current or "").strip()
    if cur:
        for r in parse_csv(cur)["rows"]:
            rows[_key(r)] = r
    msgs: list[str] = []
    added = 0
    for f in files:
        if not f["pdf"]:
            for r in parse_csv(f["text"])["rows"]:
                rows[_key(r)] = r
                added += 1
            msgs.append(f"<b>{e(f['name'])}</b>: loaded")
            continue
        pages = f.get("pages") or [f.get("text") or ""]
        allt = "\n".join(pages)
        if not re.sub(r"\s", "", allt):
            msgs.append(f"<b>{e(f['name'])}</b>: no text — scanned PDF, needs OCR")
            continue
        bills = [parse_txt(allt, f["name"])]
        if len(pages) > 1:
            per = [b for b in (parse_txt(p, f["name"]) for p in pages) if b["month"] and isfin(b[qty])]
            if len(per) >= 2 and len({b["month"] for b in per}) == len(per):
                bills = per
        for b in bills:
            if not b["month"] or not isfin(b[qty]):
                missing = " and ".join(x for x in b["miss"] if x != "cost")
                msgs.append(f"<b>{e(f['name'])}</b>: could not find {missing} — type it in below.")
                continue
            rows[b["month"]] = {"month": b["month"], qty: b[qty], "cost": b["cost"]}
            added += 1
            warn = f' <span style="color:var(--warn)">(no {", ".join(b["miss"])} found)</span>' if b["miss"] else ""
            cost = " · " + F.money(b["cost"]) if isfin(b["cost"]) else ""
            if gas:
                raw = f" ({F.fmt(b['raw'], 1)} {e(b['unit'])})" if b["unit"] and "kwh" not in b["unit"] else ""
                msgs.append(f"<b>{e(f['name'])}</b> → {b['month']}: {F.fmt(b['kwh'])} kWh{raw}{cost}{warn}")
            else:
                raw = f" ({F.fmt(b['raw'], 1)} {e(b['unit'])})" if b["unit"] and not re.match(r"^(kl|m3|m³|cum)$", b["unit"]) else ""
                msgs.append(f"<b>{e(f['name'])}</b> → {b['month']}: {F.fmt(b['kl'], 1)} kL{raw}{cost}{warn}")
    text = (gas_to_csv(rows) if gas else water_to_csv(rows)) if rows else current
    if added:
        msgs.append("<i>Gas volumes are converted to kWh (1 m³/SCM ≈ 10.55 kWh, 1 therm = 29.3 kWh). Check the figures below.</i>"
                    if gas else
                    "<i>Water is converted to kL (1 kL = 1 m³ = 1,000 litres ≈ 264 US gallons). Check the figures below.</i>")
    noun = "gas bill" if gas else "water bill"
    return {"text": text, "messages": msgs, "added": added, "replaced": False,
            "toast": f"Read {added} {noun}{'s' if added > 1 else ''}" if added else f"No {'gas' if gas else 'water'} figures found"}


def merge_gas(current: str, files: list[dict], F: Fmt) -> dict:
    return _merge_volume(current, files, "gas", F)


def merge_water(current: str, files: list[dict], F: Fmt) -> dict:
    return _merge_volume(current, files, "water", F)
