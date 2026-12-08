"""The methodology catalogues (strategies, AIRAH requirement points, G36 points and clauses) in the database.

The engines keep reading engines/data/*.json. The tables hold the same content so it can be queried and reported on;
catalogue_version (sha256 of the two source files) ties every row to the exact file it came from."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import AirahRequirement, AshraeG36Requirement, OptimisationStrategy

DATA = Path(__file__).resolve().parent.parent / "engines" / "data"
SOURCES = ("default_wb.json", "g36.json")


@lru_cache
def catalogue_version() -> str:
    """Stable across Windows/Unix checkouts: hash LF-normalised file bytes (not raw CRLF)."""
    h = hashlib.sha256()
    for name in SOURCES:
        raw = (DATA / name).read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        h.update(raw)
    return h.hexdigest()


def _load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def catalogue_rows() -> tuple[list[dict], list[dict], list[dict]]:
    """(strategies, airah requirements, g36 requirements) as plain dicts, for the seed migration and seed_catalogues."""
    ver = catalogue_version()
    wb = _load("default_wb.json")
    g36 = _load("g36.json")
    strategies = [{"catalogue_version": ver, "n": s["n"], "name": s["name"], "domain": s.get("dom"), "phase": s.get("phase"),
                   "saving": s.get("save"), "logic": s.get("logic"), "guard": s.get("guard"), "fallback": s.get("fb"),
                   "kpi": s.get("kpi"), "commissioning": s.get("cx"), "data": s} for s in wb["S"]]
    links: dict[str, list[dict]] = {}
    for link in wb["L"]:
        links.setdefault(link["tag"], []).append({"n": link["s"], "rw": link.get("rw"), "role": link.get("role"),
                                                  "why": link.get("why")})
    airah = [{"catalogue_version": ver, "tag": p["tag"], "point_id": p.get("id"), "description": p.get("desc"),
              "equipment": p.get("eq"), "object_type": p.get("obj"), "direction": p.get("dir"),
              "strategies": links.get(p["tag"], []), "data": p} for p in wb["P"]]
    g = [{"catalogue_version": ver, "kind": "point", "code": p["id"], "section": None, "description": p.get("desc"),
          "equipment": p.get("eq"), "data": p} for p in g36["P"]]
    g += [{"catalogue_version": ver, "kind": "clause", "code": c["id"], "section": c.get("sec"), "description": c.get("ti"),
           "equipment": ",".join(c.get("eqs") or []), "data": c} for c in g36["C"]]
    return strategies, airah, g


def seed_catalogues(db: Session) -> bool:
    """Insert the current catalogue version if it is not there yet. Returns True when rows were added."""
    ver = catalogue_version()
    if db.scalar(select(func.count()).select_from(OptimisationStrategy).where(OptimisationStrategy.catalogue_version == ver)):
        return False
    strategies, airah, g36 = catalogue_rows()
    db.add_all([OptimisationStrategy(**r) for r in strategies])
    db.add_all([AirahRequirement(**r) for r in airah])
    db.add_all([AshraeG36Requirement(**r) for r in g36])
    db.flush()
    return True


def is_seeded(db: Session) -> bool:
    ver = catalogue_version()
    return bool(db.scalar(select(func.count()).select_from(OptimisationStrategy)
                          .where(OptimisationStrategy.catalogue_version == ver)))
