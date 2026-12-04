"""Rule-based gap categories (docs/GAP_PRIORITISATION.md). The engine's High / Medium / Low priority is kept unchanged;
the category adds Critical (safety) and Informational (documentation only, nothing quantified) on top of it. AI findings
take their severity from finding_severity(); the model's own severity label is stored but never used.

Every result carries the id of the rule that produced it so a reviewer can trace it."""
from __future__ import annotations

import re

from .. import evidence_status as ev

CATEGORIES = ("Critical", "High", "Medium", "Low", "Informational")
PRIORITY = {"Critical": "Immediate", "High": "Short term", "Medium": "Medium term", "Low": "Long term",
            "Informational": "Long term"}

_POINT = re.compile(r"^(?:Sensor|Write point) (\S+)")
_CONFLICT = re.compile(r"written by more than one strategy|hard-codes|conflicts with design band", re.I)
_ENERGY = re.compile(r"intensity|benchmark|power factor|contract demand", re.I)
_SAFETY_LAYER = re.compile(r"safety layer", re.I)


def _point_tag(title: str) -> str | None:
    m = _POINT.match(title or "")
    return m.group(1) if m else None


def _num(v: object) -> float:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else 0.0


def gap_evidence_status(g: dict, strategy_status: dict[int, str], bill_src: str | None) -> str:
    layer, title = g.get("layer"), g.get("title") or ""
    if layer == "S" and g.get("strat"):
        return strategy_status.get(g["strat"], ev.MISSING)
    if layer == "S" and _ENERGY.search(title):
        return ev.VERIFIED if bill_src == "bills" else ev.INFERRED if bill_src == "manual" else ev.MISSING
    if _CONFLICT.search(title):
        return ev.CONFLICTING
    if re.search(r"mapped sensors not verified", title):
        return ev.MAPPED_UNVERIFIED
    return ev.MISSING


def categorise_gap(g: dict, by_tag: dict[str, dict], safety_roles: dict[str, bool], evidence: str) -> tuple[str, str]:
    """(category, rule id) for one engine gap."""
    title = g.get("title") or ""
    tag = _point_tag(title)
    p = by_tag.get(tag or "") or {}
    if tag and (safety_roles.get(tag) or ev.is_safety(None, p.get("desc") or "", tag)):
        return "Critical", "G1-safety-point"
    if _SAFETY_LAYER.search(title):
        return "Critical", "G1-safety-layer"
    pr = g.get("priority")
    if pr == "High":
        return "High", "G2-engine-high"
    if pr == "Medium":
        return "Medium", "G3-engine-medium"
    if g.get("layer") == "D" and _num(g.get("cost")) == 0 and _num(g.get("unlock")) == 0 and evidence != ev.CONFLICTING:
        return "Informational", "G5-documentation-only"
    return "Low", "G4-engine-low"


def categorise(R: dict, W: dict, strategy_status: dict[int, str]) -> list[dict]:
    safety_roles: dict[str, bool] = {}
    for l in W.get("L", []):
        if l.get("role") == "Safety":
            safety_roles[l["tag"]] = True
    out = []
    for g in R.get("gaps", []):
        es = gap_evidence_status(g, strategy_status, R.get("billSrc"))
        cat, rule = categorise_gap(g, W.get("byTag", {}), safety_roles, es)
        out.append({"category": cat, "rule": rule, "evidence_status": es})
    return out


def finding_severity(verification_status: str, *, safety: bool, linked_category: str | None) -> tuple[str, str]:
    """(severity, rule id) for an AI finding, from its validated evidence status and the requirement it refers to."""
    if verification_status in (ev.VERIFIED, ev.NOT_APPLICABLE):
        return "Informational", "F0-no-gap"
    if safety and verification_status in (ev.MISSING, ev.CONFLICTING):
        return "Critical", "F1-safety"
    if verification_status == ev.CONFLICTING:
        return "High", "F2-conflict"
    if verification_status == ev.MISSING:
        if linked_category in ("Critical", "High"):
            return "High", "F3-linked-gap"
        return "Medium", "F4-missing"
    if verification_status == ev.MAPPED_UNVERIFIED:
        return "Low", "F5-unverified"
    return "Low", "F6-inferred"
