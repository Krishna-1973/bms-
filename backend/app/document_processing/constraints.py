"""Building constraints a BMS manual states that limit what supervisory control can do.

Each one is found by a fixed pattern in the manual's own words and carries the quote and page, so a reader can check it.
Nothing here is inferred: a constraint appears only when its wording is in the text. Which optimisation strategies each one
affects is a fixed mapping to the 20 OEH strategies."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

# (key, title, pattern that must match, what it means, strategies affected)
_RULES: list[tuple[str, str, str, str, list[int]]] = [
    ("chw_setpoint", "Chilled water setpoint cannot be changed from the BMS",
     r"chilled water\s+setpoint\.?\s+This setpoint can\s?not be changed from the BMS",
     "The chillers hold their own leaving-water setpoint. Chilled water temperature reset cannot be written by the BMS "
     "until the chiller controls are integrated or replaced.", [7]),
    ("tower_plc", "Cooling towers run on a stand-alone PLC",
     r"cooling towers? that are controlled from\s+stand-?alone\s+PLC",
     "The BMS does not stage the tower fans. Condenser water reset and variable head pressure need the PLC setpoint or "
     "fan control exposed to the BMS.", [8, 16]),
    ("carpark_co", "Car park CO system runs stand-alone",
     r"CO monitoring system shall operate as a\s+stand-?alone\s+system",
     "The BMS only enables the CO system on a schedule; the fans are controlled by the CO system itself. CO demand "
     "control needs that system's outputs read, or its logic changed.", [13]),
    ("boiler_enable", "Boiler: the BMS enables it and reads temperatures, with no setpoint output",
     r"monitored and controlled points by the BMCS system:\W*Boiler 1 Enable\W*Hot Water Pump\s?1 Enable",
     "The boiler section lists an enable, pump control and hot-water temperature readings, but no setpoint. Heating hot "
     "water reset needs a setpoint the BMS can write.", [6]),
    ("n2_bus", "Field bus is N2; BACnet is not mentioned",
     None,  # special: N2 present and BACnet absent
     "Supervisory writes at priority 13 assume BACnet. The manual describes the Metasys N2 bus, so a BACnet gateway or "
     "another integration route must be confirmed before any AI write.", [1, 2, 3, 5]),
    ("vav_heaters", "Many VAV boxes have electric duct heaters",
     r"HTG#\s+Electric Duct Heater",
     "Electric reheat is separate from the hot water plant. Heating strategies do not reach it, and it needs its own "
     "lockout during optimised start and night purge.", [2, 6, 11]),
    ("fire_hardwired", "Fire controls are hard-wired by others",
     r"The BMS does not control any of the plant in fire mode\.\s+All control is done \(by others\) via hard-wired points",
     "Fire mode is outside the BMS. The AI layer needs a confirmed fire status signal so it can release control; FIRE is "
     "in the points register but is not mapped.", []),
]


def _sentence(text: str, start: int, end: int, width: int = 280) -> str:
    """The sentence around a match, cut at word boundaries and no wider than `width`."""
    a = max(text.rfind(". ", 0, start) + 2, 0, start - width // 2)
    if a > 0 and text[a - 1] != " ":  # do not start mid-word
        a = text.find(" ", a) + 1 or a
    b = text.find(". ", end)
    b = len(text) if b < 0 else b + 1
    b = min(b, end + width // 2)
    if b < len(text) and text[b:b + 1] != " " and " " in text[end:b]:  # do not stop mid-word
        b = text.rfind(" ", end, b)
    return " ".join(text[a:b].split())


def _page(pages: list[str], pat: str) -> int | None:
    for i, p in enumerate(pages, 1):
        if re.search(pat, " ".join(re.sub(r"[\uf000-\uf8ff]", " ", p).split()), re.I):
            return i
    return None


def manual_constraints(text: str, pages: list[str] | None = None) -> list[dict[str, Any]]:
    """[{key, title, detail, strategies, quote, page}] for each constraint whose wording is in the manual."""
    t = " ".join(re.sub(r"[\uf000-\uf8ff]", " ", text or "").split())  # private-use bullet glyphs from the PDF
    out: list[dict[str, Any]] = []
    for key, title, pat, detail, strat in _RULES:
        if key == "n2_bus":
            m = (re.search(r"\bN2\s+Bus\b", t, re.I) or re.search(r"\bN2\b[^.]{0,40}\b(bus|network)\b", t, re.I)
                 or re.search(r"RS-?485 ports N2", t, re.I))
            if not m or re.search(r"BACnet", t, re.I):
                continue
            pat = re.escape(m.group(0))
        elif key == "vav_heaters":
            # the VAV table's "EDH STAGES" column: count the boxes that list a heater stage
            m = re.search(r"VAV # FED FROM[^|]{0,40}?EDH STAGES", t) or re.search(pat, t, re.I)
            if not m:
                continue
            all_rows = re.findall(r"(VAV\d+-\d+)\s+AHU[\w-]+/Level \d+\s+\S+\s+(?:\d+|xxx)\s+(?:\d+|xxx)\s+(\d+|-)", t)
            rows = dict(all_rows)
            n_h = sum(1 for v in rows.values() if v != "-")
            if rows and n_h:
                dups = [k for k, cnt in Counter(r[0] for r in all_rows).items() if cnt > 1]
                dup_note = f" ({len(all_rows)} rows; {', '.join(dups)} duplicated)" if dups else ""
                title = f"Many VAV boxes have electric duct heaters ({n_h} of {len(rows)} listed)"
                detail = detail + f" The manual's VAV table lists a heater stage (EDH) on {n_h} of {len(rows)} unique boxes{dup_note}."
        else:
            m = re.search(pat, t, re.I)
            if not m:
                continue
        out.append({"key": key, "title": title, "detail": detail, "strategies": strat,
                    "quote": _sentence(t, m.start(), m.end())[:300], "page": _page(pages or [], pat)})
    # the manual's own date: a 2006 document says nothing about changes since
    dates = re.findall(r"\b(\d{1,2})/(\d{1,2})/((?:19|20)\d\d)\b", t[:6000])
    if dates:
        d, mth, y = max(dates, key=lambda x: (x[2], x[1], x[0]))
        out.append({"key": "dated", "title": f"The manual is dated {y}",
                    "detail": f"Latest revision {d}/{mth}/{y}. Changes made since then are not in it, so point lists, "
                              "sequences and setpoints must be confirmed against the as-built system.",
                    "strategies": [], "quote": f"Revision History … {d}/{mth}/{y}", "page": 2 if pages else None})
    return out


def existing_metering(text: str) -> list[str]:
    """Energy points the manual says the BMS already monitors (its "Energy Monitor" list), as written."""
    t = re.sub(r"[\uf000-\uf8ff•]", "|", text or "")
    t = " ".join(t.split())
    m = re.search(r"Energy Monitor\s+The following points are monitored by the BMCS system:(?P<b>.*?)(?=\s\d\.\d\s+[A-Z][a-z])", t)
    if not m:
        return []
    items = [x.strip(" |") for x in m["b"].split("|")]
    items = [x for x in items if x]
    if len(items) <= 1:  # no bullet glyphs: split where a new "Electrical/Chilled/Hot Water ..." point starts
        items = [x.strip() for x in re.split(r"\s(?=(?:Electrical Consumption|Chilled Water Flow|Hot Water Flow|Gas|Water) )", m["b"]) if x.strip()]
    return items
