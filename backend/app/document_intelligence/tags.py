"""Metadata tags on a chunk for filtered retrieval: framework mentioned, equipment named, requirement references.
Tags are pattern matches on the text itself, so they only ever point at what the document says."""
from __future__ import annotations

import re

AIRAH = re.compile(r"\bAIRAH\b|\bDA\s?28\b|\bOEH\b|traceability matrix", re.I)
G36 = re.compile(r"\bG\s?36\b|Guideline\s+36|ASHRAE\s+36", re.I)

EQUIPMENT_CODE = re.compile(
    r"\b(AHU|FCU|VAV|CHLR|CH|CHWP|CWP|HWP|PCHWP|SCHWP|BLR|CT|PAU|FAU|EF|SF|RF|HX|PHE|MAU|DOAS|RTU|ACU|CRAC|HRU|ERV)"
    r"[-_ ]?(\d{1,3}[A-Z]?)\b")
EQUIPMENT_TYPE = {
    "chiller": r"\bchillers?\b", "boiler": r"\bboilers?\b", "cooling_tower": r"\bcooling\s+towers?\b",
    "ahu": r"\bAHUs?\b|\bair\s+handling\s+units?\b", "fcu": r"\bFCUs?\b|\bfan\s+coil", "vav": r"\bVAVs?\b|variable\s+air\s+volume",
    "pump": r"\bpumps?\b", "heat_exchanger": r"\bheat\s+exchangers?\b|\bPHE\b", "exhaust": r"\bexhaust\s+fans?\b",
    "ventilation": r"\bventilation\b|\boutside\s+air\b|\bfresh\s+air\b", "vsd": r"\bVSDs?\b|\bVFDs?\b|variable\s+speed\s+drive",
    "meter": r"\bsub-?meters?\b|\benergy\s+meters?\b",
}
EQUIPMENT_TYPE_RE = {k: re.compile(v, re.I) for k, v in EQUIPMENT_TYPE.items()}
G36_CLAUSE = re.compile(r"\b5\.(\d{1,2})(?:\.(\d{1,2}))?(?:\.(\d{1,2}))?(?:\.(\d{1,2}))?\b")
STRATEGY_REF = re.compile(r"\bstrateg(?:y|ies)\s+(\d{1,2})\b", re.I)


def frameworks(text: str) -> list[str]:
    out = []
    if AIRAH.search(text):
        out.append("AIRAH")
    if G36.search(text):
        out.append("G36")
    return out


def equipment(text: str) -> list[str]:
    codes = {f"{m.group(1).upper()}-{m.group(2).upper()}" for m in EQUIPMENT_CODE.finditer(text)}
    types = {f"type:{k}" for k, rx in EQUIPMENT_TYPE_RE.items() if rx.search(text)}
    return sorted(codes)[:40] + sorted(types)


def refs(text: str, g36_context: bool) -> list[str]:
    out: set[str] = set()
    if g36_context:
        for m in G36_CLAUSE.finditer(text):
            out.add(m.group(0))
    for m in STRATEGY_REF.finditer(text):
        n = int(m.group(1))
        if 1 <= n <= 20:
            out.add(f"S{n}")
    return sorted(out)[:40]


def tag(text: str, doc_frameworks: list[str] | None = None) -> tuple[list[str], list[str], list[str]]:
    fw = sorted(set(frameworks(text)) | set(doc_frameworks or []))
    return fw, equipment(text), refs(text, "G36" in fw)
