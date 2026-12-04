"""Rule-based document classification. A rule match is stated with its reason; anything unmatched is 'other' with low
confidence, for the AI classifier (when available) or the user to settle.

Kinds that change the analysis inputs (bills, manual, matrices, point lists) are only ever *suggested* here: the
document is applied as such only when the user says so (an explicit kind on upload, or 'apply')."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .extract import Extracted


@dataclass
class Classification:
    kind: str
    confidence: float
    reason: str
    method: str = "rules"
    suggested_input_kind: str | None = None

    def as_dict(self) -> dict:
        return {"kind": self.kind, "confidence": round(self.confidence, 2), "reason": self.reason, "method": self.method,
                "suggested_input_kind": self.suggested_input_kind}


def _any(text: str, *patterns: str) -> str | None:
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            return m.group(0)
    return None


def _headers(ex: Extracted) -> list[str]:
    for t in ex.tables:
        if t.rows:
            return [c.lower() for c in t.rows[0]]
    return []


def classify(ex: Extracted, filename: str) -> Classification:
    name = filename.lower()
    head = "\n".join(s.text for s in ex.segments[:80])[:20000]
    sample = f"{name}\n{ex.title or ''}\n{head}"
    hdr = _headers(ex)
    hj = " ".join(hdr)

    if any(re.search(r"point.?mapping", s, re.I) for s in ex.sheets):
        return Classification("other", 0.9, 'workbook has a "Point_Mapping" sheet (ASHRAE G36 point matrix)',
                              suggested_input_kind="matrix_g36")
    if any(re.search(r"points register", s, re.I) for s in ex.sheets) and any(re.search(r"traceab", s, re.I) for s in ex.sheets):
        return Classification("other", 0.9, "workbook has Points Register and Traceability sheets (AIRAH DA28 matrix)",
                              suggested_input_kind="matrix_airah")
    if hdr and re.search(r"\bmonth\b|\bperiod\b|\bdate\b", hj):
        if re.search(r"gas|therm|scm|mmbtu|\bgj\b", hj):
            return Classification("other", 0.85, "table with month and gas-use columns", suggested_input_kind="gas_bill")
        if re.search(r"water|\bkl\b|litre|gallon|ccf", hj):
            return Classification("other", 0.85, "table with month and water-use columns", suggested_input_kind="water_bill")
        if re.search(r"kwh|units|consumption", hj) and len(ex.tables[0].rows) <= 60:
            return Classification("other", 0.85, "table with month and kWh columns", suggested_input_kind="electricity_bill")
    if hdr and re.search(r"time|timestamp|date", hdr[0]) and len(ex.tables[0].rows) > 48:
        return Classification("trend_log", 0.8, "time-stamped table with many rows")
    if hdr and re.search(r"\b(point|object|tag)\b", hj) and re.search(r"name|description|address|instance|type", hj):
        return Classification("bms_export", 0.8, "table with BMS point / object columns", suggested_input_kind="pointlist")
    m = _any(sample, r"functional\s+description", r"sequences?\s+of\s+operations?", r"control\s+philosophy",
             r"description\s+of\s+operation", r"control\s+narrative")
    if m:
        return Classification("functional_description", 0.8, f'mentions "{m}"')
    m = _any(sample, r"energy\s+audit", r"ASHRAE\s+level\s+(1|2|3|I|II|III)", r"audit\s+report", r"energy\s+assessment")
    if m:
        return Classification("energy_audit", 0.8, f'mentions "{m}"')
    m = _any(sample, r"equipment\s+schedule", r"plant\s+schedule", r"schedule\s+of\s+(equipment|plant)", r"asset\s+register")
    if m or (hdr and re.search(r"capacity|kw\b|kwr", hj) and re.search(r"model|manufacturer|make", hj)):
        return Classification("equipment_schedule", 0.8, f'mentions "{m}"' if m else "table with capacity and model columns")
    m = _any(sample, r"guideline\s+36", r"ASHRAE\s+G36", r"AIRAH\s+DA\s?28", r"\bDA28\b")
    if m and len(re.findall(r"\bshall\b", head, re.I)) >= 3:
        return Classification("reference_standard", 0.75, f'mentions "{m}" and states requirements ("shall")')
    m = _any(sample, r"building\s+(user\s+)?(manual|guide)", r"operation\s+(and|&)\s+maintenance", r"\bO\s?&\s?M\s+manual",
             r"user\s+manual", r"building\s+log\s?book")
    if m:
        return Classification("other", 0.75, f'mentions "{m}"', suggested_input_kind="manual")
    m = _any(sample, r"tax\s+invoice", r"electricity\s+(bill|invoice|account)", r"units\s+consumed", r"amount\s+due")
    if m:
        k = "gas_bill" if re.search(r"\btherms?\b|\bgas\b", sample, re.I) else \
            "water_bill" if re.search(r"\bwater\b|\bkL\b", sample) else "electricity_bill"
        return Classification("other", 0.7, f'mentions "{m}"', suggested_input_kind=k)
    if m := _any(sample, r"guideline\s+36", r"\bAIRAH\b", r"\bstandard\b"):
        return Classification("reference_standard", 0.5, f'mentions "{m}"')
    return Classification("other", 0.3, "no rule matched")
