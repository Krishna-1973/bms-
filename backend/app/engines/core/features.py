"""Plant detection in the manual text and the automatic N/A rules it drives."""
from __future__ import annotations

import re

from ..ashrae_g36.catalogue import g36_applicable, g36_equip
from ..jsutil import rx, test

_PRODUCT_DESC = re.compile(
    r"\b(?:DX9100|NAE|ADS|VMA|XT-\d+|XP-\d+|AP-VMA|TE-\d+|Selection Chart|Code Number|"
    r"Web browser software|Microsoft Windows|extended architect software|real-time clock|"
    r"extendable I/O|24 VAC power supply|RS-?485|RS232)\b"
    r"|\bOperation and monitoring of the other Building services\b",
    re.I,
)


def sentences(t: str) -> list[str]:
    return [s.strip() for s in rx(r"(?<=[.!?])\s+|\n+", "").split(t or "") if s and s.strip()]


def prose(t: str) -> str:
    """The manual as running text: contents lines (dot leaders) are dropped, and a line that was only wrapped by the page
    (the previous line has no full stop and this one starts in lower case) is joined to it. Without this a rule that wraps
    over two lines is never seen whole, and a contents entry counts as the manual describing the strategy."""
    out: list[str] = []
    for line in (t or "").split("\n"):
        if test(r"\.{5,}\s*\d*\s*$", line):
            continue
        if out and line[:1].islower() and not test(r"[.!?:]\s*$", out[-1]):
            out[-1] = out[-1].rstrip() + " " + line.lstrip()
        else:
            out.append(line)
    return "\n".join(out)


def quote_page(quote: str, pages: list[str] | None) -> int | None:
    """1-based page of the first page that contains `quote` (whitespace-normalised); None if unknown."""
    if not quote or quote == "not found" or not pages:
        return None
    probe = re.sub(r"\s+", " ", quote).strip()[:80]
    for i, p in enumerate(pages):
        if probe and probe in re.sub(r"\s+", " ", p or ""):
            return i + 1
    return None


_NEG_CLAUSE = re.compile(
    r"\b(?:fixed|constant|manual|internal|own|disabled|cannot|no|static pressure control)\b"
    r"|\bnot\s+(?:reset|modulat\w*|optimi[sz]\w*|control\w*|adjust\w*)",
    re.I,
)


def _matched_clauses(t: str, f: dict) -> list[str]:
    """Subject hits that are control clauses and are not rejected by the strategy's neg filter.

    Once a subject sentence is chosen, pos / fixed checks run only on that clause (Fix 5 / Fix 6) —
    never on the rest of the manual body.
    """
    neg = f.get("neg")
    out: list[str] = []
    for s in sentences(prose(t)):
        if not test(f["subj"], s) or not _is_clause(s):
            continue
        if neg and test(neg, s):
            continue
        out.append(s)
    return out


def feature(t: str, f: dict | None, pages: list[str] | None = None) -> dict:
    """What the manual says about one strategy. Always returns quote and page (page may be None)."""
    if not f:
        return {"state": "absent", "quote": "not found", "page": None}
    ss = _matched_clauses(t, f)
    if not ss:
        return {"state": "absent", "quote": "not found", "page": None}
    # Evaluate pos / fixed only on each matched clause, not on the whole manual (Fix 6).
    yes = next((s for s in ss if test(f["pos"], s) and not test(r"\b(no|not|without|fixed)\b", s)), None)
    if yes:
        return {"state": "yes", "quote": yes, "page": quote_page(yes, pages)}
    neg = next((s for s in ss if _NEG_CLAUSE.search(s)), None)
    if neg:
        return {"state": "no", "quote": neg, "page": quote_page(neg, pages)}
    return {"state": "absent", "quote": "not found", "page": None}


def _is_prose(s: str) -> bool:
    w = s.split()
    alpha = [x for x in w if any(c.isalpha() for c in x)]
    return len(w) >= 7 and len(alpha) >= 4 and sum(1 for x in alpha if x.islower()) / len(alpha) >= 0.5


def _is_clause(s: str) -> bool:
    """True when a sentence is a prose control clause rather than a naming table, abbreviation list, or product description.

    Figure captions that name a control action (reset / trim / setpoint band) are kept so #3 can cite a SAT
    reset figure without pulling in unrelated supply-air alarm text elsewhere (Fix 6).
    """
    if _PRODUCT_DESC.search(s):
        return False
    if test(r"^Figure\s+\d", s) and test(r"reset|trim|set\s*-?point|°\s*C|oC", s):
        return True
    if test(r"^(?:\d+\.)+\d*\s|^Figure\s+\d|^[\uf000-\uf8ff•]", s):
        return False
    return _is_prose(s) or test(r"\bno\b", s)


def is_reference_line(s: str, labels: bool = True) -> bool:
    """True when a line looks like a contents entry, legend, or naming-table row rather than a control clause."""
    t = (s or "").strip()
    if not t:
        return False
    if test(r"\.{5,}\s*\d*\s*$", t):
        return True
    if labels and not _is_prose(t):
        return True
    return False


def auto_na(W: dict, ST: dict, M: dict, t: str, basis: str) -> None:
    """Set heating / air-cooled / carpark / EEV (AIRAH) or unused G36 equipment points to N/A from the manual."""
    eq_on = g36_equip(t or "") if basis == "G36" else None
    has = M.get("has", {})

    def rule(p: dict) -> bool:
        if p["sub"] == "Heating" or p["tag"] in ("AHU-HWV", "VAV-RHV", "ZN-HSP", "BLR-FIRE"):
            return not has.get("heating")
        if p["tag"] == "GAS-M":
            return not has.get("gas") and not has.get("heating")
        if p.get("eq") == "Air-cooled condenser":
            return not has.get("aircooled")
        if p.get("eq") == "Carpark":
            return not has.get("carpark")
        if test(r"^EEV-", p["tag"], ""):
            return not has.get("dx")
        return False

    for p in W["P"]:
        st = ST.get(p["tag"])
        if not st or st.get("user"):
            continue
        na = (not g36_applicable(p, t or "", eq_on)) if p.get("g36") else rule(p)
        if na:
            st["s"] = 3
        elif st["s"] == 3 and st.get("auto"):
            st["s"] = 0
        st["auto"] = na
