"""Facts from a building manual, each with its page, the pattern that found it and a confidence class.

The values are the ones the original parsers (parseManual, parseSite, extractEnergy, the strategy feature patterns)
read from the whole text — the same values the engines use. This module only adds provenance:
    stated   the manual states the value (the number is on the page)
    derived  computed from stated values (hours/week from opening times × days, kWh from kWh/m² × area, sq ft → m²,
             HVAC share summed from an end-use split, cost from spend per m²)
    inferred implied by wording (currency from the symbols used, a system present because it is mentioned)
Every fact starts unverified."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from ..document_processing.manual import extract_energy, parse_manual, parse_site
from ..engines.core.features import feature, sentences
from ..engines.jsutil import Fmt, isfin, num
from ..engines.patterns import FEAT
from ..engines.reference import default_wb


@dataclass
class Fact:
    field: str
    category: str
    value: str
    method: str
    confidence: str
    numeric_value: float | None = None
    unit: str | None = None
    page: int | None = None
    quote: str | None = None

    def dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Equipment:
    equipment_type: str
    name: str
    quantity: int | None
    capacity: float | None
    capacity_unit: str | None
    page: int | None
    quote: str
    confidence: str


def _numbers(v: float) -> list[str]:
    if float(v).is_integer():
        i = int(v)
        return list(dict.fromkeys([f"{i:,}", str(i)]))
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return list(dict.fromkeys([f"{v:,}", s, s.lstrip("0")]))


def _line_with(page: str, needles: list[str]) -> str | None:
    for line in page.splitlines():
        if any(re.search(r"(?<![\d,.])" + re.escape(n) + r"(?![\d])", line) for n in needles if n):
            return re.sub(r"\s+", " ", line).strip()[:300]
    return None


class _Locator:
    def __init__(self, pages: list[str]):
        self.pages = pages or [""]

    def by_parse(self, fn: Callable[[str], Any], value: Any) -> int | None:
        """First page on which the same parser, run on that page alone, finds the same value."""
        for i, p in enumerate(self.pages):
            try:
                v = fn(p)
            except Exception:  # noqa: BLE001, S112 - a page fragment can trip a parser; it just isn't the page
                continue
            if v == value or (isinstance(v, float) and isinstance(value, float) and abs(v - value) < 1e-9):
                return i + 1
        return None

    def by_text(self, text: str | None) -> int | None:
        if not text:
            return None
        probe = re.sub(r"\s+", " ", text).strip()[:80]
        for i, p in enumerate(self.pages):
            if probe and probe in re.sub(r"\s+", " ", p):
                return i + 1
        return None

    def numeric(self, page: int | None, v: float) -> str | None:
        if page is None:
            return None
        return _line_with(self.pages[page - 1], _numbers(v))


def _fmt(v: float) -> str:
    return f"{int(v):,}" if float(v).is_integer() else f"{v:,.4g}" if abs(v) < 1 else f"{v:,.2f}".rstrip("0").rstrip(".")


_CLOCK = r"\d{1,2}(?:[:.]\d{2})?\s*[ap]\.?m\.?"
_SCHEDULE = re.compile(r"(" + _CLOCK + r")\s*(?:to|-|–|&|and|until)\s*(" + _CLOCK + r")", re.I)


def _clock(x: str) -> str:
    """'7.00 pm' / '7:00 p.m.' / '6pm' -> '7:00pm' / '6pm'."""
    m = re.match(r"(\d{1,2})(?:[:.](\d{2}))?\s*([ap])", x.strip(), re.I)
    return f"{m.group(1)}{':' + m.group(2) if m.group(2) else ''}{m.group(3).lower()}m" if m else x.strip()


def _schedules(pages: list[str], limit: int = 6) -> list[Fact]:
    """Clock-time ranges the manual gives for a time schedule ("run the units from 7:00am to 6:00pm"). They are shown as
    evidence only: the manual does not say which days, so they never set the weekly hours the engines use."""
    out: list[Fact] = []
    seen: set[str] = set()
    for i, page in enumerate(pages, start=1):
        flat = re.sub(r"\s+", " ", page)
        for m in _SCHEDULE.finditer(flat):
            a, b = (_clock(x) for x in m.groups())
            start = max(flat.rfind(". ", 0, m.start()) + 2, m.start() - 170, 0)
            quote = flat[start:m.end() + 30].strip()
            if not re.search(r"schedul|run|operat|enabl|start|allowed", quote, re.I):
                continue
            key = f"{a}-{b}".lower() + quote[:40].lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(Fact("schedule", "site", f"{a} to {b}", "time-range pattern", "stated", page=i, quote=quote[:300]))
            if len(out) >= limit:
                return out
    return out


def extract_facts(pages: list[str], manual_name: str = "", currency: str | None = None) -> list[Fact]:
    t = "".join(pages)
    if not t.strip():
        return []
    loc = _Locator(pages)
    M = parse_manual(t)
    P = parse_site(t, manual_name)
    E = extract_energy(t, M.get("area") or float("nan"), Fmt(currency or P.get("cur") or "£|en-GB"))
    out: list[Fact] = []

    def number(field: str, cat: str, v: Any, unit: str | None, method: str, fn: Callable[[str], Any] | None,
               confidence: str | None = None, quote: str | None = None) -> None:
        if v is None or not isinstance(v, (int, float)) or not isfin(v):
            return
        page = loc.by_parse(fn, v) if fn else None
        page = page or loc.by_text(quote)
        q = quote or loc.numeric(page, v)
        conf = confidence or ("stated" if q and any(n in q for n in _numbers(v)) else "derived")
        out.append(Fact(field, cat, _fmt(v), method, conf, float(v), unit, page, q))

    # site
    if P.get("name"):
        in_text = P["name"].lower() in re.sub(r"\s+", " ", t).lower()
        page = loc.by_text(P["name"]) if in_text else None
        out.append(Fact("name", "site", P["name"], "findBuildingName" if in_text else "manual file name",
                        "stated" if in_text else "inferred", page=page,
                        quote=_line_with(pages[page - 1], [P["name"]]) if page else None))
    if P.get("address"):
        page = loc.by_text(P["address"])
        out.append(Fact("address", "site", P["address"], "cover page street address", "stated", page=page,
                        quote=_line_with(pages[page - 1], [P["address"]]) if page else P["address"]))
    if P.get("cur"):
        out.append(Fact("currency", "site", P["cur"].split("|")[0], "currency symbol count", "inferred"))
    area_stated = re.search(r"([\d][\d,]*(?:\.\d+)?)\s*(m²|m2\b|sq\.?\s*m\b|sqm|square met(?:er|re)s?)", t, re.I)
    number("area", "site", M.get("area"), "m²", "parseManual.area" if area_stated else "parseManual.area (sq ft × 0.0929)",
           lambda p: parse_manual(p).get("area"), "stated" if area_stated else "derived")
    if M.get("hoursWeek") is not None:
        page = loc.by_text(M.get("hoursText"))
        out.append(Fact("hours", "site", _fmt(M["hoursWeek"]), "parseManual.hours (span × days)", "derived",
                        float(M["hoursWeek"]), "h/week", page, M.get("hoursText")))
    out.extend(_schedules(pages))
    number("zone_setpoint", "controls", M.get("zoneSP"), "°C", "parseManual.zoneSP", lambda p: parse_manual(p).get("zoneSP"))
    number("deadband", "controls", M.get("deadband"), "K", "parseManual.deadband", lambda p: parse_manual(p).get("deadband"))
    number("contract_demand", "energy", M.get("contract"), None, "parseManual.contract",
           lambda p: parse_manual(p).get("contract"))
    number("bench", "energy", P.get("bench"), "kWh/m²/yr", "parseSite.bench", lambda p: parse_site(p).get("bench"))
    number("dem", "energy", P.get("dem"), "per kVA/month", "parseSite.dem", lambda p: parse_site(p).get("dem"))
    if E.get("rate"):
        number("rate", "energy", E["rate"], "per kWh", "extractEnergy.rate",
               lambda p: extract_energy(p, float("nan")).get("rate"))
    else:
        number("rate", "energy", P.get("rate"), "per kWh", "parseSite.rate", lambda p: parse_site(p).get("rate"))
    if E.get("hvac"):
        out.append(Fact("hvac", "energy", _fmt(E["hvac"]), "extractEnergy.end-use split (sum of HVAC items)", "derived",
                        float(E["hvac"]), "%", loc.by_parse(lambda p: extract_energy(p, float("nan")).get("hvac"), E["hvac"])))
    else:
        number("hvac", "energy", P.get("hvac"), "%", "parseSite.hvac", lambda p: parse_site(p).get("hvac"))

    # energy
    if E.get("kwh"):
        stated = "annual kWh" in E["found"]
        how = "annual kWh" if stated else ("EUI × floor area" if "EUI × floor area" in E["found"] else "monthly average × 12")
        number("annual_kwh", "energy", E["kwh"], "kWh/yr", f"extractEnergy ({how})", None,
               "stated" if stated else "derived", E.get("kwhQuote"))
    number("eui", "energy", E.get("eui"), "kWh/m²/yr", "extractEnergy.eui", lambda p: extract_energy(p, float("nan")).get("eui"))
    if E.get("monthly"):
        out.append(Fact("monthly_kwh", "energy", f"{len(E['monthly'])} months", "extractEnergy.monthly", "stated",
                        float(len(E["monthly"])), "months"))
    if E.get("cost"):
        stated = "annual cost" in E["found"]
        number("annual_cost", "energy", E["cost"], None, "extractEnergy.cost" if stated else "extractEnergy (spend per m² × area)",
               None, "stated" if stated else "derived")
    number("peak_demand", "energy", E.get("peak"), E.get("peakU"), "extractEnergy.peak",
           lambda p: extract_energy(p, float("nan")).get("peak"))
    number("power_factor", "energy", E.get("pf"), None, "extractEnergy.pf", lambda p: extract_energy(p, float("nan")).get("pf"))

    # systems the analysis keys N/A decisions on
    labels = {"heating": "Heating plant", "aircooled": "Air-cooled plant", "carpark": "Car park", "dx": "DX / EEV equipment",
              "gas": "Gas supply"}
    for k, present in (M.get("has") or {}).items():
        out.append(Fact(f"has_{k}", "systems", f"{labels.get(k, k)}: {'detected' if present else 'not detected'}",
                        "parseManual.has (keywords)", "inferred",
                        page=loc.by_parse(lambda p, k=k: (parse_manual(p).get("has") or {}).get(k) or None, True)
                        if present else None))

    # strategy capabilities described in the manual
    names = {s["n"]: s["name"] for s in default_wb()["S"]}
    for n, f in FEAT.items():
        r = feature(t, f)
        if r["state"] == "absent":
            continue
        out.append(Fact(f"strategy_{n}", "controls",
                        "described" if r["state"] == "yes" else "mentioned, capability not described",
                        f"feature pattern #{n} ({names.get(n, '')})", "stated", page=loc.by_text(r["quote"]),
                        quote=re.sub(r"\s+", " ", r["quote"]).strip()[:300]))
    return out


_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
          "eleven": 11, "twelve": 12, "single": 1, "twin": 2, "dual": 2}
EQUIPMENT = (
    ("chiller", "Chiller", r"chillers?"),
    ("cooling_tower", "Cooling tower", r"cooling\s+towers?"),
    ("boiler", "Boiler", r"boilers?"),
    ("ahu", "Air handling unit", r"\bAHUs?\b|air[\s-]handling\s+units?"),
    ("fcu", "Fan coil unit", r"\bFCUs?\b|fan[\s-]coil\s+units?"),
    ("vav", "VAV terminal", r"\bVAV\s+(?:boxes|box|terminals?|units?)\b"),
    ("heat_pump", "Heat pump", r"heat\s+pumps?"),
    ("vrf", "VRF / VRV system", r"\bVR[FV]\b"),
    ("pump", "Pump", r"\b(?:chilled|condenser|heating|hot)\s+water\s+pumps?\b"),
    ("doas", "Dedicated outdoor air system", r"\bDOAS\b|dedicated\s+outdoor\s+air"),
)


# Items a manual names by tag (CH-1, CT-2, BLR-1, AHU 7-1, CHWP-3): the number of distinct tags is the count of units.
# The regexes capture the tag; one distinct capture is one unit.
TAGGED = (
    ("chiller", "Chiller", (r"\bCH-(\d+)\b", r"\bchillers?\s+(\d+)\b")),
    ("cooling_tower", "Cooling tower", (r"\bCT-(\d+)\b", r"\bcooling\s+towers?\s+(\d+)\b")),
    ("boiler", "Boiler", (r"\bBLR-(\d+)\b", r"\bboilers?\s+(\d+)\b")),
    ("ahu", "Air handling unit", (r"\bAHU[\s-]?(\d{1,2}-\d{1,2})\b",)),
    ("pump", "Pump", (r"\b((?:CHWP|CDWP|SCDWP|HWP)-\d+)\b",)),
)

# A number that is part of a section heading ("3.1.10 Cooling Tower Fans"), a contents line ("....... 22") or a
# naming-convention legend entry ("HP# Heat Pump") is not a quantity of equipment.
def _dotted_number(text: str, start: int, end: int) -> bool:
    """Whether text[start:end] is one part of a dotted number such as the 12 in '3.1.12'."""
    return bool(re.search(r"\d\.$", text[:start]) or re.match(r"\.\d", text[end:]))


_LEGEND = re.compile(r"\b[A-Z]{2,6}#\s")
_CONTENTS = re.compile(r"\.{4,}")


def _tagged_equipment(pages: list[str]) -> dict[str, Equipment]:
    out: dict[str, Equipment] = {}
    for kind, label, pats in TAGGED:
        tags: set[str] = set()
        first: tuple[int, str] | None = None
        for pi, page in enumerate(pages or []):
            for line in page.splitlines():
                if _CONTENTS.search(line):
                    continue
                for p in pats:
                    for m in re.finditer(p, line, re.I):
                        # "Chiller 1" and "CH-1" are the same unit; pumps and AHUs keep their full tag
                        tags.add(m.group(1).upper() if kind in ("pump", "ahu") else m.group(1))
                        if first is None:
                            first = (pi + 1, re.sub(r"\s+", " ", line).strip())
        if len(tags) >= 1 and first is not None:
            shown = ", ".join(sorted(tags, key=lambda x: (len(x), x))[:12]) + (" …" if len(tags) > 12 else "")
            out[kind] = Equipment(kind, label, len(tags), None, None, first[0],
                                  f"{first[1]} ({len(tags)} distinct in the manual: {shown})"[:300], "derived")
    return out


def extract_equipment(pages: list[str]) -> list[Equipment]:
    """One entry per plant type. The count is the number of distinct tagged units the manual names (CH-1..CH-3 is three
    chillers). Otherwise the first sentence that states a quantity or capacity, else the first mention."""
    found: dict[str, Equipment] = _tagged_equipment(pages)
    tagged = set(found)
    for pi, page in enumerate(pages or []):
        for s in sentences(page):
            for kind, label, pat in EQUIPMENT:
                if kind in tagged:
                    continue
                prev = found.get(kind)
                if prev is not None and (prev.quantity or prev.capacity):
                    continue
                m = re.search(pat, s, re.I)
                if not m or re.search(r"\b(no|without|not\s+(?:have|fitted|installed))\b[^.]{0,20}" + pat, s, re.I):
                    continue
                if _CONTENTS.search(s) or _LEGEND.search(s):
                    continue
                before = s[:m.start()]
                q = re.search(r"\b(\d{1,3}|" + "|".join(_WORDS) + r")\s*(?:x|no\.?|nos\.?)?\s*(?:[\w()/-]+\s+){0,4}$", before, re.I)
                qty = None
                if q and _dotted_number(before, q.start(1), q.end(1)):
                    q = None  # "3.1.12 Supplementary Condenser Water Pump": 12 numbers a section, it is not a quantity
                if q:
                    w = q.group(1).lower()
                    qty = int(w) if w.isdigit() else _WORDS.get(w)
                cap = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(kWr|kW|TR|tons?|MW)\b", s[m.start():m.start() + 160])
                if prev is not None and not (qty or cap):
                    continue
                found[kind] = Equipment(kind, label, qty, num(cap.group(1)) if cap else None, cap.group(2) if cap else None,
                                        pi + 1, re.sub(r"\s+", " ", s).strip()[:300], "stated" if qty else "inferred")
    return list(found.values())
