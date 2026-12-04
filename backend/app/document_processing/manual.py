"""Building manual parsing: site facts, energy figures and building name (port of parseManual, extractEnergy,
findBuildingName and parseSite)."""
from __future__ import annotations

import re
from typing import Any

from ..engines.jsutil import NAN, Fmt, count, isfin, jsround, jsstr, jsum, num, rx, search, test

MON = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def parse_manual(t: str) -> dict:
    t = t or ""
    r: dict[str, Any] = {}
    m = search(r"([\d][\d,]*(?:\.\d+)?)\s*(m²|m2\b|sq\.?\s*m\b|sqm|square met(?:er|re)s?)", t)
    if m:
        r["area"] = num(m.group(1))
    else:
        m = search(r"([\d][\d,]*(?:\.\d+)?)\s*(sq\.?\s*ft|sqft|square feet|ft²)", t)
        if m:
            r["area"] = jsround(num(m.group(1)) * 0.0929)
    hs = search(r"(occupied|operating|occupancy|business|office)\s+hours?[^\n]*", t)
    if hs:
        s = hs.group(0)
        tm = search(r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\s*(?:-|–|to)\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?", s)
        if tm:
            a = int(tm.group(1)) + (int(tm.group(2)) if tm.group(2) else 0) / 60
            b = int(tm.group(4)) + (int(tm.group(5)) if tm.group(5) else 0) / 60
            if tm.group(3) and test(r"pm", tm.group(3)) and a < 12:
                a += 12
            if tm.group(6) and test(r"pm", tm.group(6)) and b < 12:
                b += 12
            if b <= a:
                b += 12
            d = 5
            if test(r"saturday|\bsat\b|6\s*days", s):
                d = 6
            if test(r"sunday|7\s*days|daily|24\s*\/\s*7|every day", s):
                d = 7
            r["hoursWeek"] = jsround((b - a) * d)
            r["hoursText"] = s.strip()
    m = search(r"(space|zone|room|indoor)[^.\n]{0,30}set\s*-?\s*point[^.\n\d]{0,20}(\d{2}(?:\.\d)?)\s*°?\s*C", t)
    if m:
        r["zoneSP"] = float(m.group(2))
    # \s* in "out side": PDF text often breaks the line there ("out \nside air"), which hid the 19–24 °C reset band
    mr = search(r"(?:rescheduled|reset)\s+between\s+(\d{2}(?:\.\d)?)\s*[o°]?\s*C\s+and\s+(\d{2}(?:\.\d)?)\s*[o°]?\s*C(?:[^.]|\(adj\.\)){0,80}?(?:out\s*side|outdoor)\s+air", t)
    if mr:
        r["zoneReset"] = (float(mr.group(1)), float(mr.group(2)))
    m = search(r"dead\s*-?\s*band[^.\n\d]{0,10}(\d(?:\.\d)?)", t)
    if m:
        r["deadband"] = float(m.group(1))
    m = search(r"contract(?:ed)?\s+(?:max(?:imum)?\s+)?demand[^.\n\d]{0,15}([\d,]+)\s*(kVA|kW)", t)
    if m:
        r["contract"] = num(m.group(1))
    r["has"] = {
        "heating": test(r"boiler|heating hot water|\bHHW\b|heat pump|reheat", t) and not test(r"no heating", t),
        "aircooled": test(r"air.cooled", t),
        "carpark": test(r"car\s?park", t),
        "dx": test(r"expansion valve|\bEEV\b|\bDX\b|packaged", t),
        "gas": test(r"\bgas\b", t),
    }
    return r


_BAD = r"saving|save|reduc|avoid|after|drop|target|benchmark|could|would|proposed|expected|lower|decrease|potential|recover|generat|pv|solar|capacity|rated|install"


def extract_energy(t: str, area_hint: float, F: Fmt | None = None) -> dict:
    """Energy figures from the building manual, used when no bills are given."""
    F = F or Fmt()
    E: dict[str, Any] = {"found": []}
    if not t or not t.strip():
        return E
    T = re.sub("\u00a0", " ", t)
    T = re.sub("[\u2009\u202f]", " ", T)
    area = area_hint if isfin(area_hint) and area_hint > 0 else NAN

    def mul(u: str) -> float:
        return 1e6 if test(r"gwh", u) else 1e3 if test(r"mwh", u) else 1

    def ctx(i: int, b: int = 90) -> str:
        return T[max(0, i - b):i].lower()

    cand = []
    reK = r"([\d][\d,]*(?:\.\d+)?)\s*(kwh|mwh|gwh)\b(?!\s*\/|\s*(?:per|\/)\s*(?:m|sq|square|room|key|guest|year\s*per))"
    for m in rx(reK, "i").finditer(T):
        v = num(m.group(1)) * mul(m.group(2))
        if not (v > 1000):
            continue
        c = ctx(m.start())
        if test(r"\b(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t(ember)?)?|oct(ober)?|nov(ember)?|dec(ember)?)\b[^\n\d]{0,6}((19|20)\d\d)?[^\n\d]{0,4}$",
                T[max(0, m.start() - 30):m.start()]):
            continue
        sc = 0
        if test(r"annual|year|yearly|per annum|p\.a\.|12.month|20\d\d", c, ""):
            sc += 3
        if test(r"consum|usage|use\b|used|total|demand|bill", c, ""):
            sc += 2
        if test(r"electric", c, ""):
            sc += 2
        if test(r"\bgas\b|natural gas|lpg|diesel|fuel", c[-40:], ""):
            sc -= 6
        if test(_BAD, c[-60:], ""):
            sc -= 5
        if test(r"month|jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec", c[-25:], ""):
            sc -= 3
        q = T[max(0, m.start() - 60):m.end()]
        q = rx(r"\s+", "").sub(" ", q)
        q = rx(r"^\S*\s", "").sub("", q, count=1).strip()
        cand.append({"v": v, "sc": sc, "i": m.start(), "q": q})
    cand.sort(key=lambda c: (-c["sc"], -c["v"]))
    if cand and cand[0]["sc"] >= 2:
        E["kwh"] = cand[0]["v"]
        E["found"].append("annual kWh")
        E["kwhQuote"] = cand[0]["q"]
    # EUI fallback
    for m in rx(r"([\d]+(?:\.\d+)?)\s*kwh\s*(?:\/|per)\s*(?:m²|m2|sq\.?\s*m|sqm|square met)", "i").finditer(T):
        c = ctx(m.start(), 60)
        nxt = T[m.start():m.start() + len(m.group(0)) + 40].lower()
        if test(_BAD, c[-40:], "") or test(r"target|benchmark", nxt[len(m.group(0)):], ""):
            continue
        E["eui"] = float(m.group(1))
        break
    if not E.get("kwh") and E.get("eui") and area > 0:
        E["kwh"] = E["eui"] * area
        E["found"].append("EUI × floor area")
        E["kwhQuote"] = f"{jsstr(E['eui'])} kWh/m² × {F.fmt(area)} m²"
    # monthly kWh
    mon: dict[int, float] = {}
    reM = r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b[\s\-\/,.:'’]*(?:(?:19|20)\d{2})?[\s:=\-–|,]*([\d][\d,]*(?:\.\d+)?)\s*(kwh|mwh)?"
    for m in rx(reM, "i").finditer(T):
        k = MON.index(m.group(1)[:3].lower()) if m.group(1)[:3].lower() in MON else -1
        v = num(m.group(2)) * (mul(m.group(3)) if m.group(3) else 1)
        if k >= 0 and v >= 100 and k not in mon:
            mon[k] = v
    mk = sorted(mon)
    if len(mk) >= 6:
        avg = jsum(mon[k] for k in mk) / len(mk)
        ok = not E.get("kwh") or (avg * 12 > E["kwh"] * 0.5 and avg * 12 < E["kwh"] * 1.6)
        if ok:
            E["monthly"] = [{"k": k, "kwh": mon[k]} for k in mk]
            E["found"].append(f"{len(mk)} monthly values")
    # tariff and cost
    m = search(r"(£|€|\$|₹|rs\.?|inr|gbp|usd|aud|eur)\s*([\d]+(?:\.\d+)?)\s*(?:\/|per)\s*kwh", T)
    if m:
        E["rate"] = float(m.group(2))
    else:
        m = search(r"([\d]+(?:\.\d+)?)\s*p\s*(?:\/|per)\s*kwh", T)
        if m:
            E["rate"] = float(m.group(1)) / 100
    if E.get("rate"):
        E["found"].append("tariff")
    m = search(r"(annual|yearly|total|12.month)?[^.\n]{0,30}(electricity|energy|utility|power)\s*(cost|spend|bill|expenditure)s?[^\d\n£€$₹]{0,25}(£|€|\$|₹|rs\.?|inr|gbp|usd|aud|eur)\s*([\d][\d,]*(?:\.\d+)?)\s*(k|m|million|thousand|lakh|crore)?\b", T)
    if m:
        u = (m.group(6) or "").lower()
        f = 1e3 if u in ("k", "thousand") else 1e6 if u in ("m", "million") else 1e5 if u == "lakh" else 1e7 if u == "crore" else 1
        v = num(m.group(5)) * f
        if v > 1000:
            E["cost"] = v
            E["found"].append("annual cost")
    if not E.get("cost") and area > 0:
        sm = (search(r"spend\s*(?:\/|per)\s*m[²2][^\n£€$₹]{0,60}?(£|€|\$|₹)\s*([\d]+(?:\.\d+)?)\s*\/\s*m", T)
              or search(r"(?:energy|electricity|utility)\s*(?:spend|cost)[^\n\d]{0,25}(£|€|\$|₹)\s*([\d]+(?:\.\d+)?)\s*(?:\/|per)\s*m[²2]", T))
        if sm:
            E["cost"] = float(sm.group(2)) * area
            E["found"].append("spend per m²")
    # demand and power factor
    m = search(r"(?:maximum|peak|max\.?)\s*(?:electrical\s*)?demand[^\d\n]{0,20}([\d,]+(?:\.\d+)?)\s*(kva|kw)\b", T)
    if m:
        E["peak"] = num(m.group(1))
        E["peakU"] = m.group(2).lower()
        E["found"].append("peak demand")
    m = search(r"power\s*factor[^\d\n]{0,15}(0?\.\d+|1\.0+)", T)
    if m:
        E["pf"] = float(m.group(1))
        E["found"].append("power factor")
    # HVAC share from an end-use split
    hv = []
    for m in rx(r"\b(space heating|heating|cooling|chillers?|fans?|ahus?|fcus?|pumps?|ventilation|hvac)\b(?:\s*\([^)]*\))?[^%\d\n]{0,14}(\d{1,2}(?:\.\d+)?)\s*%", "i").finditer(T):
        c = T[max(0, m.start() - 10):m.start()].lower()
        if test(r"(water|dhw)\s*$", c, ""):
            continue
        hv.append(float(m.group(2)))
    hsum = jsum(hv)
    if len(hv) >= 2 and 10 <= hsum <= 90:
        E["hvac"] = jsround(hsum)
        E["found"].append("HVAC share")
    if not (E.get("kwh", 0) > 0) and E.get("monthly"):
        E["kwh"] = jsum(x["kwh"] for x in E["monthly"]) * 12 / len(E["monthly"])
    if not (E.get("kwh", 0) > 0):
        return E
    # monthly rows for the analysis
    tot = E["kwh"]
    if E.get("monthly"):
        s = jsum(x["kwh"] for x in E["monthly"]) * 12 / len(E["monthly"])
        f = tot / s
        rows = [{"month": MON[x["k"]][0].upper() + MON[x["k"]][1:], "kwh": x["kwh"] * f} for x in E["monthly"]]
        E["flat"] = False
    else:
        rows = [{"month": k[0].upper() + k[1:], "kwh": tot / 12} for k in MON]
        E["flat"] = True
    sumk = jsum(r["kwh"] for r in rows)
    peak, pu, pf = E.get("peak"), E.get("peakU"), E.get("pf")
    out = []
    for r in rows:
        if E.get("cost"):
            cost = E["cost"] * r["kwh"] / sumk * len(rows) / 12
        elif E.get("rate"):
            cost = r["kwh"] * E["rate"]
        else:
            cost = NAN
        out.append({**r,
                    "kw": peak if peak and pu == "kw" else NAN,
                    "kva": peak if peak and pu == "kva" else NAN,
                    "pf": pf if pf and 0 < pf <= 1 else NAN,
                    "cost": cost})
    E["rows"] = out
    return E


# ---------------------------------------------------------------- building name

_NOTNAME = r"manual|operation|maintenance|o\s*&\s*m\b|contents|index|handbook|guide|document|report|page\s*\d|section|chapter|revision|rev\.|confidential|prepared|submitted|issued|date|version|table|figure|copyright|all rights|www\.|@|^\d+(\.\d+)*\s"
_NAMEWORD = r"\b(tower|towers|building|bldg|bhavan|bhawan|complex|mall|hotel|hospital|plaza|park|centre|center|campus|house|square|residency|heights|apartments?|court|arcade|hub|block|wing|estate|city|one|mansion|palace|resorts?|suites|inn|college|university|school|institute|office|headquarters|hq|factory|plant|data\s*cent(?:er|re)|warehouse|terminal|airport|station|stadium|clinic|lab(?:oratory)?s?|citadines|tech\s*park|it\s*park|sez)\b"


def clean_name(v: Any) -> str:
    v = rx(r"\s+", "").sub(" ", str(v or ""))
    v = rx(r"\s*[-–—|:]\s*(building\s+)?(user|operation(?:s)?|o\s*&\s*m|operation\s+and\s+maintenance|maintenance|facility|bms|hvac)?\s*(manual|handbook|guide|document)\b.*$", "i").sub("", v, count=1)
    v = rx(r"^(the\s+)?(building\s+)?(user|o\s*&\s*m|operation\s+and\s+maintenance)\s+manual\s*(for|of|[-–—:])\s*", "i").sub("", v, count=1)
    v = rx(r"\s*\((?:from|see|ref)[^)]*\)?.*$", "i").sub("", v, count=1)
    v = rx(r"[\s,;:.\-–—|]+$", "").sub("", v, count=1)
    return v.strip()


def ok_name(v: str) -> bool:
    return bool(v) and 3 <= len(v) <= 80 and test(r"[a-z]", v) and not test(r"^\d", v, "") and not test(_NOTNAME, v) \
        and len(rx(r"\s+", "").split(v)) <= 12 and not test(r"[.!?]\s+[a-z]", v)


def find_building_name(t: str, manual_name: str = "") -> str:
    lines = [rx(r"\s+", "").sub(" ", l).strip() for l in re.split(r"\r?\n", t)]
    lines = [l for l in lines if l]
    LBL = r"^(?:name\s+of\s+(?:the\s+)?(?:building|premises|site|property|project|facility)|(?:building|site|property|project|facility|premises|asset)\s*(?:name|title|description)?|building\s+description)\b"
    for i in range(min(len(lines), 400)):
        L = lines[i]
        m = search(LBL, L)
        if not m:
            continue
        rest = L[len(m.group(0)):]
        sep = search(r"^\s*(?::|\s[-–—]\s|[–—]|\|)\s*(.*)$", rest)
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if sep:
            v = clean_name(sep.group(1))
            if ok_name(v):
                return v
            if not sep.group(1).strip() and nxt:
                v2 = clean_name(nxt)
                if ok_name(v2):
                    return v2
        elif not rest.strip() and test(r"name|title", m.group(0)) and nxt:
            v2 = clean_name(rx(r"^[:\-–—|]\s*", "").sub("", nxt, count=1))
            if ok_name(v2):
                return v2
        elif test(r"^\s{0,3}\S", rest, "") and test(r"name", m.group(0)):
            v = clean_name(rx(r"^\s*(?:is|=)\s*", "i").sub("", rest, count=1))
            if ok_name(v) and not test(r"^\s*(of|for|and|to|in|is\s+(?:a|the))\b", rest):
                return v
    for L in lines[:40]:
        v = clean_name(L)
        if ok_name(v) and test(_NAMEWORD, v) and not test(r"\b(is|are|was|has|have|will|shall|should|serves?|supplies|provides?|controls?|runs?)\b", v) \
                and test(r"[A-Z]", v[0], ""):
            return v
    for L in lines[:60]:
        mm = (search(r"^(.{3,70}?)\s*[-–—|:]\s*(?:building\s+)?(?:user|o\s*&\s*m|operation(?:s)?(?:\s+and\s+maintenance)?|facility|bms)?\s*manual\b", L)
              or search(r"manual\s+(?:for|of)\s+(?:the\s+)?(.{3,70})$", L))
        if mm:
            v = clean_name(mm.group(1))
            if ok_name(v):
                return v
    if manual_name:
        n = rx(r"\.[a-z0-9]+$", "i").sub("", manual_name, count=1)
        n = rx(r"[_]+", "").sub(" ", n)
        n = rx(r"\b(bum|o&m|om|user|building|operation|maintenance|manual|final|draft|rev\s*\d*|v\d+(\.\d+)*)\b", "i").sub(" ", n)
        n = rx(r"\s*-\s*$", "").sub("", n, count=1)
        n = rx(r"\s+", "").sub(" ", n)
        v = clean_name(n)
        if len(v) >= 3 and test(r"[a-z]", v):
            return v
    return ""


# ---------------------------------------------------------------- site settings from the manual

def file_spelling(name: str, manual_name: str) -> str:
    """A name read from the manual text, respelled to the file name's spelling when the two differ only by a typo
    ("Picadily Tower" in the text, "Piccadilly Tower" in the file name). Names that differ more are left alone."""
    if not name or not manual_name:
        return name
    import difflib
    words = re.findall(r"[A-Za-z][A-Za-z'’-]*", re.sub(r"\.[A-Za-z0-9]+$", "", manual_name))
    n = len(name.split())
    for i in range(len(words) - n + 1):
        cand = " ".join(words[i:i + n])
        if cand.lower() != name.lower() and difflib.SequenceMatcher(None, cand.lower(), name.lower()).ratio() >= 0.88:
            return cand
    return name


_STREET = (
    r"Street|St\.?|Road|Rd\.?|Avenue|Ave\.?|Drive|Dr\.?|Place|Pl\.?|Way|Lane|Ln\.?|"
    r"Parade|Pde\.?|Highway|Hwy\.?|Boulevard|Blvd\.?|Crescent|Cres\.?|Terrace|Tce\.?"
)


def find_cover_address(t: str) -> str:
    """Street address from the manual cover (e.g. '133 Castlereagh Street Sydney'), not a contents entry."""
    lines = [re.sub(r"\s+", " ", l).strip() for l in re.split(r"\r?\n", t or "")]
    lines = [l for l in lines if l][:25]
    rx_addr = re.compile(
        rf"^(\d{{1,5}}\s+[A-Za-z][A-Za-z0-9'’.\- ]{{2,50}}\b(?:{_STREET})\b(?:[,\s]+[A-Za-z][A-Za-z .'-]{{1,40}})?)$",
        re.I,
    )
    for l in lines:
        if re.search(r"\.{4,}|table of contents|revision\s+history|^\d+\.\d+", l, re.I):
            continue
        m = rx_addr.match(l)
        if m:
            return m.group(1).strip(" ,;")
    return ""


def parse_site(t: str, manual_name: str = "") -> dict:
    r: dict[str, Any] = {}
    if not t or not t.strip():
        return r
    r["name"] = file_spelling(find_building_name(t, manual_name), manual_name)
    if addr := find_cover_address(t):
        r["address"] = addr
    cnt = {
        "£|en-GB": count(r"£|\bGBP\b|pence", t, ""),
        # case-sensitive: "RS232" (a serial port in manuals) must not read as the rupee sign "Rs"
        "₹|en-IN": count(r"₹|(?<![A-Za-z])Rs\.?\s?\d|\bINR\b|\b[Ll]akhs?\b|\b[Cc]rores?\b|\b[Rr]upees?\b|\bBEE\b|\bECBC\b", t, ""),
        "A$|en-AU": count(r"A\$|\bAUD\b", t, ""),
        "$|en-US": count(r"(?<![A-Z])\$|\bUSD\b", t, ""),
    }
    cnt["$|en-US"] = max(0, cnt["$|en-US"] - cnt["A$|en-AU"])
    best = sorted(cnt.items(), key=lambda kv: -kv[1])[0]
    if best[1] > 0:
        r["cur"] = best[0]
    m = (search(r"(?:target|benchmark)[^\n\d]{0,40}?([\d]+(?:\.\d+)?)\s*kwh\s*\/\s*(?:m²|m2|sq\.?\s*m)", t)
         or search(r"([\d]+(?:\.\d+)?)\s*kwh\s*\/\s*(?:m²|m2|sq\.?\s*m)[^\n\d]{0,25}(?:target|benchmark)", t))
    if m and 10 < float(m.group(1)) < 1000:
        r["bench"] = float(m.group(1))
    if "bench" not in r:
        m = search(r"(?:bee|nabers|energy\s*star|benchmark|target)\D{0,30}?(\d{2,3}(?:\.\d+)?)\s*kwh", t)
        if m and 10 < float(m.group(1)) < 1000:
            r["bench"] = float(m.group(1))
    m = (search(r"(?:demand|md|kva)\s+charges?[^\n\d]{0,30}([\d,]+(?:\.\d+)?)\s*(?:\/|per)\s*kva", t)
         or search(r"([\d,]+(?:\.\d+)?)\s*(?:\/|per)\s*kva(?:\s*(?:\/|per)\s*month)?[^\n]{0,20}demand", t))
    if m:
        r["dem"] = num(m.group(1))
    if r.get("dem") is None:
        m = search(r"([\d,]+(?:\.\d+)?)\s*(?:\/|per)\s*kva\b", t)
        if m and num(m.group(1)) > 0:
            r["dem"] = num(m.group(1))
    m = search(r"(?:tariff|energy\s+(?:rate|charge)|unit\s+(?:rate|cost|price)|electricity\s+(?:rate|price|cost)|rate)[^\n\d]{0,30}?(?:rs\.?|₹|£|\$|a\$|inr|gbp|usd|aud)?\s*([\d]+(?:\.\d+)?)\s*(?:\/|per)\s*(?:kwh|unit)", t)
    if m:
        r["rate"] = float(m.group(1))
    else:
        m = search(r"([\d]+(?:\.\d+)?)\s*(?:rs\.?|₹|rupees?)?\s*(?:\/|per)\s*(?:kwh|unit)\b", t)
        if m and float(m.group(1)) > 0:
            r["rate"] = float(m.group(1))
    m = (search(r"\b(?:hvac|air[\s-]?conditioning|heating,?\s+ventilation(?:\s+and|\s*&)\s+air[\s-]?conditioning)\b[^\n\d%]{0,40}(\d{1,2}(?:\.\d+)?)\s*%", t)
         or search(r"(\d{1,2}(?:\.\d+)?)\s*%[^\n\d]{0,25}\b(?:hvac|air[\s-]?conditioning)\b", t))
    if m and 10 <= float(m.group(1)) <= 90:
        r["hvac"] = float(m.group(1))
    return r


SITE_FIELDS = ["name", "currency", "area", "hours", "bench", "hvac", "dem", "rate"]


def site_suggestions(t: str, area_value: Any, manual_name: str = "") -> dict:
    """What fillSite would put in each site field: {field: (value, blank)}; value None = not in manual."""
    M = parse_manual(t)
    P = parse_site(t, manual_name)
    E = extract_energy(t, M.get("area") or num(area_value))
    return {
        # blank=None: a manual that does not state a name must not erase the building's name
        "name": (P.get("name") or None, None),
        "currency": (P.get("cur"), None),
        "area": (M.get("area"), ""),
        "hours": (M.get("hoursWeek"), ""),
        "bench": (P.get("bench"), ""),
        "hvac": (E.get("hvac") or P.get("hvac"), ""),
        "dem": (P.get("dem"), "0"),
        "rate": (E.get("rate") or P.get("rate"), ""),
    }


def apply_site_suggestions(site: dict, t: str, user_fields: set[str], manual_name: str = "") -> dict:
    """Server-side fillSite: update non-edited site fields from the manual. Returns {field: source tag}."""
    has = bool((t or "").strip())
    sug = site_suggestions(t or "", site.get("area"), manual_name)
    tags: dict[str, str] = {}
    for field, (v, blank) in sug.items():
        present = v is not None and v != "" and not (isinstance(v, float) and not isfin(v))
        if present:
            if field not in user_fields:
                site[field] = v
            tags[field] = "edited" if field in user_fields else "from manual"
        elif field in user_fields:
            tags[field] = "edited"
        elif has:
            if blank is not None:
                site[field] = None if blank == "" else num(blank)
            tags[field] = "not in manual — enter"
        else:
            tags[field] = ""
    return tags


_CLK = r"\d{1,2}(?:[:.]\d{2})?\s*[ap]\.?m\.?"


def schedule_text(t: str) -> str:
    """The unit run schedule a manual states ("7:00am to 6:00pm"), as written, preferring a range next to "unit"/"AHU".
    Evidence text only: it does not set the weekly hours, which a clock range alone cannot give."""
    flat = " ".join((t or "").split())
    rng = [m for m in re.finditer(r"(" + _CLK + r")\s*(?:to|-|–|until)\s*(" + _CLK + r")", flat, re.I)]
    if not rng:
        return ""
    near = next((m for m in rng if re.search(r"units?|AHU|air.handling", flat[max(0, m.start() - 120):m.start()], re.I)), None)
    m = near or rng[0]
    a, b = re.sub(r"\s+", "", m.group(1)), re.sub(r"\s+", "", m.group(2))
    return f"{a} to {b}" + (" (units, adjustable)" if near else "")


_RESET_BAND = re.compile(
    r"(?:rescheduled|reset)\s+between\s+(\d{2})\s*[o°]?\s*C\s+and\s+(\d{2})\s*[o°]?\s*C(?:[^.]|\(adj\.\)){0,80}?(?:out\s*side|outdoor)\s+air",
    re.I,
)


def setpoint_range(t: str) -> tuple[float, float] | None:
    """The room reset band (low, high) °C when the manual states one (e.g. 19–24); None if none."""
    m = _RESET_BAND.search(" ".join((t or "").split()))
    return (float(m.group(1)), float(m.group(2))) if m else None


_SAT_COOL = re.compile(
    r"(?:cooling|cool)\s+(?:SAT|supply\s+air(?:\s+temp(?:erature)?)?)\s*(?:reset\s*)?(?:band|range|set\s*-?point)?[^0-9]{0,20}"
    r"(\d{2})\s*[o°]?\s*C?\s*(?:–|-|to)\s*(\d{2})\s*[o°]?\s*C"
    r"|(\d{2})\s*[o°]?\s*C?\s*(?:–|-|to)\s*(\d{2})\s*[o°]?\s*C[^.]{0,40}cooling",
    re.I,
)
_SAT_HEAT = re.compile(
    r"(?:heating|heat)\s+(?:SAT|supply\s+air(?:\s+temp(?:erature)?)?)\s*(?:reset\s*)?(?:band|range|set\s*-?point)?[^0-9]{0,20}"
    r"(\d{2})\s*[o°]?\s*C?\s*(?:–|-|to)\s*(\d{2})\s*[o°]?\s*C"
    r"|(\d{2})\s*[o°]?\s*C?\s*(?:–|-|to)\s*(\d{2})\s*[o°]?\s*C[^.]{0,40}heating",
    re.I,
)


def sat_reset_bands(t: str) -> dict[str, tuple[float, float]]:
    """Cooling / heating SAT reset bands (°C) stated in the manual (e.g. cooling 13–20, heating 22–30)."""
    flat = " ".join((t or "").split())
    out: dict[str, tuple[float, float]] = {}
    m = _SAT_COOL.search(flat)
    if m:
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        out["cooling"] = (float(a), float(b))
    m = _SAT_HEAT.search(flat)
    if m:
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        out["heating"] = (float(a), float(b))
    return out


def setpoint_text(t: str) -> str:
    """The room temperature setpoint a manual states when no single figure is given: an outside-air reset band and/or a
    fixed override ("19–24 °C reset with outside air; 22 °C fixed")."""
    flat = " ".join((t or "").split())
    parts = []
    m = _RESET_BAND.search(flat)
    if m:
        parts.append(f"{m.group(1)}–{m.group(2)} °C reset with outside air")
    m = re.search(r"room\s+set\s*-?\s*point\s+of\s+(\d{2}(?:\.\d)?)\s*[o°]?\s*C", flat, re.I)
    if m:
        parts.append(f"{m.group(1)} °C fixed (flag from the graphic)")
    return "; ".join(parts)
