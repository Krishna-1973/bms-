"""Evidence statuses. Deterministic: derived from the point register, the clause test records, the manual text and the
detected conflicts. Confidence is a separate measure and never upgrades a status.

Point level (the register's status codes):
    2 verified      -> VERIFIED
    1 mapped        -> MAPPED_UNVERIFIED  (a person mapped it, or a point-list tag match: auto-mapped is never verified)
    3 not applicable-> NOT_APPLICABLE
    0 not mapped    -> MISSING

Requirement level (a strategy, a clause, a requirement row): see aggregate()."""
from __future__ import annotations

import re

VERIFIED, MAPPED_UNVERIFIED, INFERRED = "VERIFIED", "MAPPED_UNVERIFIED", "INFERRED"
MISSING, CONFLICTING, NOT_APPLICABLE = "MISSING", "CONFLICTING", "NOT_APPLICABLE"
STATUSES = (VERIFIED, MAPPED_UNVERIFIED, INFERRED, MISSING, CONFLICTING, NOT_APPLICABLE)

LABEL = {VERIFIED: "Verified", MAPPED_UNVERIFIED: "Mapped, not verified", INFERRED: "Inferred from documents",
         MISSING: "Missing", CONFLICTING: "Conflicting evidence", NOT_APPLICABLE: "Not applicable"}

_SAFETY = re.compile(r"freez|low.?limit|high.?static|smoke|fire|emergency|\bEMG\b|life.?safety|safety", re.I)


def point_status(s: int | None) -> str:
    return {2: VERIFIED, 1: MAPPED_UNVERIFIED, 3: NOT_APPLICABLE}.get(int(s or 0), MISSING)


def is_safety(role: str | None = None, desc: str = "", tag: str = "") -> bool:
    return role == "Safety" or bool(_SAFETY.search(f"{desc} {tag}"))


def point_record(tag: str, st: dict | None, method: str | None, wb_point: dict | None, role: str | None = None,
                 rw: str | None = None) -> dict:
    st = st or {}
    p = wb_point or {}
    s = int(st.get("s") or 0)
    return {"tag": tag, "desc": p.get("desc") or "", "stag": p.get("stag"), "role": role, "rw": rw,
            "status": point_status(s), "auto_mapped": s == 1 and method == "pointlist",
            "auto_na": s == 3 and bool(st.get("auto")), "ref": st.get("ref") or "",
            "safety": is_safety(role, p.get("desc") or "", tag)}


def aggregate(point_statuses: list[str], *, applicable: bool = True, conflicting: bool = False,
              documentary: bool = False, tested_pass: bool | None = None) -> str:
    """Status of a requirement from its points.

    - not applicable (out of scope, or every point N/A)            -> NOT_APPLICABLE
    - sources disagree (see services.conflicts)                     -> CONFLICTING
    - every live point verified, and the test passed where a test
      record applies (tested_pass not None)                         -> VERIFIED
    - every live point mapped or verified                           -> MAPPED_UNVERIFIED
    - a document describes it but points are missing                -> INFERRED
    - otherwise                                                     -> MISSING
    """
    if not applicable:
        return NOT_APPLICABLE
    if conflicting:
        return CONFLICTING
    live = [s for s in point_statuses if s != NOT_APPLICABLE]
    if not live:
        return INFERRED if documentary else NOT_APPLICABLE if point_statuses else MISSING
    if all(s == VERIFIED for s in live) and tested_pass is not False:
        return VERIFIED
    if all(s in (VERIFIED, MAPPED_UNVERIFIED) for s in live):
        return MAPPED_UNVERIFIED
    if documentary:
        return INFERRED
    return MISSING


def counts(records: list[dict]) -> dict[str, int]:
    c = {k: 0 for k in STATUSES}
    for r in records:
        c[r["status"]] += 1
    c["auto_mapped"] = sum(1 for r in records if r.get("auto_mapped"))
    c["total"] = len(records)
    return c
