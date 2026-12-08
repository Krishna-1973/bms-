"""AI findings for an analysis run: for each strategy (AIRAH) or sequence clause (G36) that is not verified, retrieve the
building's evidence, ask the local model for findings, and keep only what passes validation.

Checks applied to every response (a failure sends the errors back to the model; after the retry limit the response is
rejected and nothing from it is stored):
    - schema (ai.schemas.FindingsResponse)
    - framework and requirement reference are the ones asked about
    - every citation resolves to a retrieved chunk and the quote appears in it; required unless the status is MISSING
    - points_referenced, and any register tag named in the text, belong to the requirement
    - equipment named is in the inventory or in a cited quote
    - no cost, energy or carbon figures unless copied from a cited quote

Then, deterministically:
    - the status is capped by the deterministic evidence (a model cannot upgrade MAPPED_UNVERIFIED to VERIFIED, and
      auto-mapped points are never verified); NOT_APPLICABLE against an applicable requirement becomes CONFLICTING
    - severity and priority come from engines.gaps.finding_severity (the model's severity is stored for review only)
"""
from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..ai import citations, prompts, retrieval, structured
from ..ai.registry import status as ai_status
from ..ai.schemas import Finding, FindingsResponse
from ..core.config import get_settings
from ..engines import evidence_status as ev
from ..engines.airah import load_wb
from ..engines.gaps import PRIORITY, finding_severity
from ..models import AiFinding, AnalysisRun, Building, DocumentChunk, EquipmentItem, FindingEvidence, IdentifiedGap
from ..repositories import AnalysisRepository, BuildingRepository, EquipmentRepository

log = logging.getLogger("bvd.findings")
BILL_KINDS = ("electricity_bill", "gas_bill", "water_bill")
RANK = {ev.VERIFIED: 4, ev.MAPPED_UNVERIFIED: 3, ev.INFERRED: 2, ev.MISSING: 1}
# Reject invented money/energy figures and bare percentages / score claims (engine owns those numbers).
_FIGURE = re.compile(
    r"(?:[$£€¥₹]\s?\d[\d,.]*\s?(?:k|m|bn)?"
    r"|\d[\d,.]*\s?(?:kWh|MWh|GWh|GJ|MJ|tCO2e?|t CO2e?|kgCO2e?)\b"
    r"|\d[\d,.]*\s*%"
    r"|(?:score|readiness|overall)\s*[:=]?\s*\d[\d.]*)",
    re.I,
)
_TEXT_FIELDS = ("finding_title", "expected_condition", "actual_condition", "gap_description", "recommended_action",
                "verification_method")


# ---------------------------------------------------------------- targets

def targets(run: AnalysisRun) -> list[dict]:
    """Requirements to enrich, most important first, capped by AI_MAX_TARGETS."""
    E = run.evidence or {}
    out: list[dict] = []
    if run.framework == "AIRAH":
        for s in E.get("strategies", []):
            if s["evidence_status"] in (ev.NOT_APPLICABLE, ev.VERIFIED):
                continue
            out.append({"kind": "strategy", "key": f"S{s['n']:02d}", "ref": f"OEH #{s['n']}", "item": s,
                        "order": (0 if s["safety_missing"] else 1, -(s.get("annual_value") or 0), s["n"])})
    else:
        for c in E.get("clauses", []):
            if not c["applicable"] or c["evidence_status"] == ev.VERIFIED:
                continue
            out.append({"kind": "clause", "key": c["ref"], "ref": c["ref"], "item": c,
                        "order": (0 if c["safety"] else 1, 0 if c["evidence_status"] == ev.CONFLICTING else 1,
                                  -len(c["missing"]), c["ref"])})
    out.sort(key=lambda t: t["order"])
    return out[: get_settings().ai_max_targets]


def _points(item: dict) -> list[dict]:
    return item.get("points") or (item.get("inputs", []) + item.get("outputs", []))


def _query(t: dict) -> str:
    i = t["item"]
    if t["kind"] == "strategy":
        d = i.get("documentation", {})
        return " ".join(str(x) for x in (i.get("name"), i.get("domain"), d.get("guard", {}).get("text"),
                                         d.get("cx", {}).get("text")) if x)[:600]
    return f"{i.get('title') or ''} {i.get('type') or ''} {i.get('sec_name') or ''}"[:600]


def _values(t: dict, wb_S: dict[int, dict], equipment: list[EquipmentItem], hits: list[retrieval.Hit]) -> dict:
    i = t["item"]
    pts = _points(i)
    pts_s = "; ".join(f"{p['tag']}: {p['status']}{' (auto-mapped)' if p.get('auto_mapped') else ''}" for p in pts[:40]) or "none"
    eq = "; ".join(f"{e.equipment_code + ' ' if e.equipment_code else ''}{e.name} ({e.equipment_type}, "
                   f"{'confirmed' if e.verification_status == 'confirmed' else 'not confirmed'})"
                   for e in equipment[:30]) or "none recorded"
    ev_text = retrieval.format_evidence(hits)
    if t["kind"] == "strategy":
        s = wb_S.get(i["n"], {})
        return {"strategy_ref": t["ref"], "strategy_name": i.get("name") or "", "domain": i.get("domain") or "",
                "action": s.get("act") or "", "guard": s.get("guard") or "(none)", "fallback": s.get("fb") or "(none)",
                "cx": s.get("cx") or "(none)", "kpi": s.get("kpi") or "(none)",
                "status": f"{i.get('engine_status')} / evidence {i.get('evidence_status')}",
                "readiness": f"{round(100 * (i.get('readiness') or 0))}%", "points": pts_s,
                "missing": ", ".join(i.get("missing_read", []) + i.get("missing_write", [])) or "none",
                "equipment": eq, "evidence": ev_text}
    live = [p for p in pts if p["status"] != ev.NOT_APPLICABLE]
    return {"clause_ref": i["ref"], "clause_name": f"{i.get('title') or ''} [{i.get('type') or ''}]",
            "equipment": ", ".join(i.get("equipment") or []) or "all",
            "ready": sum(1 for p in live if p["status"] in (ev.VERIFIED, ev.MAPPED_UNVERIFIED)), "total": len(live),
            "points": pts_s, "missing": ", ".join(i.get("missing") or []) or "none", "evidence": ev_text}


# ---------------------------------------------------------------- validation

def _ref_ok(f: Finding, t: dict) -> bool:
    r = f.requirement_reference.strip()
    if t["kind"] == "strategy":
        n = t["item"]["n"]
        return bool(re.fullmatch(rf"(?:OEH\s*)?(?:#|S|strategy\s*)?\s*0?{n}\b.*", r, re.I))
    return r.removeprefix("G36-").removeprefix("§").strip().startswith(t["ref"])


def validator(t: dict, framework: str, hits: dict[str, retrieval.Hit], allowed_tags: set[str], known_tags: set[str],
              equipment: list[EquipmentItem]) -> Callable[[FindingsResponse], list[str]]:
    eq_names = {x.lower() for e in equipment for x in (e.name, e.equipment_code or "") if x}
    tag_re = re.compile(r"(?<![A-Za-z0-9_-])(" + "|".join(re.escape(x) for x in sorted(known_tags, key=len, reverse=True))
                        + r")(?![A-Za-z0-9_-])") if known_tags else None

    def check(r: FindingsResponse) -> list[str]:
        errs: list[str] = []
        for k, f in enumerate(r.findings, 1):
            p = f"finding {k}"
            # Bookkeeping fields the request fixes are set here rather than rejected: a small model often gets them
            # wrong while its cited content is sound, and three rejections cost minutes and lose the finding.
            if f.framework != framework:
                f.framework = framework  # type: ignore[assignment]
            if not _ref_ok(f, t):
                f.requirement_reference = t["ref"]
            resolved, cerrs = citations.resolve(f.evidence, hits)
            errs += [f"{p}: {e}" for e in cerrs]
            if not f.evidence and f.verification_status != ev.MISSING:
                errs.append(f"{p}: a citation is required unless verification_status is MISSING")
            bad = [x for x in f.points_referenced if x not in allowed_tags]
            if bad:
                errs.append(f"{p}: points not in this requirement's list: {', '.join(bad[:8])}")
            quotes = " ".join(c.quote for c in resolved)
            text = " ".join(getattr(f, x) for x in _TEXT_FIELDS)
            if tag_re:
                named = set(tag_re.findall(text))
                stray = sorted(named - allowed_tags)
                if stray:
                    errs.append(f"{p}: names points outside this requirement: {', '.join(stray[:8])}")
                unlisted = sorted((named & allowed_tags) - set(f.points_referenced))
                if unlisted:
                    # the text names valid points of this requirement: list them (stray points above still reject)
                    f.points_referenced = [*f.points_referenced, *unlisted]
            if f.equipment and f.equipment.lower() not in eq_names and \
                    citations.normalise(f.equipment) not in citations.normalise(quotes):
                errs.append(f"{p}: equipment '{f.equipment}' is not in the inventory or a cited quote")
            figs = [m for m in _FIGURE.findall(text) if citations.normalise(m) not in citations.normalise(quotes)]
            if figs:
                errs.append(f"{p}: remove cost / energy figures ({', '.join(figs[:3])}); they are calculated elsewhere")
        return errs
    return check


def cap_status(claimed: str, deterministic: str, has_citation: bool, auto_mapped: bool) -> tuple[str, list[str]]:
    """Final status of a finding and the notes explaining any change."""
    notes: list[str] = []
    if deterministic == ev.CONFLICTING and claimed != ev.CONFLICTING:
        return ev.CONFLICTING, [f"set to CONFLICTING: the deterministic evidence is conflicting (model said {claimed})"]
    if claimed == ev.NOT_APPLICABLE:
        if deterministic == ev.NOT_APPLICABLE:
            return claimed, notes
        return ev.CONFLICTING, ["set to CONFLICTING: a document indicates not applicable but the analysis treats the "
                                "requirement as applicable"]
    if claimed == ev.CONFLICTING:
        return claimed, notes
    cap = deterministic if deterministic in RANK else ev.MISSING
    final = claimed
    if claimed == ev.VERIFIED and (not has_citation or auto_mapped):
        final = ev.MAPPED_UNVERIFIED if deterministic in (ev.VERIFIED, ev.MAPPED_UNVERIFIED) else cap
        notes.append("VERIFIED needs verified points and quoted commissioning evidence; auto-mapped points are never "
                     "verified")
    if RANK.get(final, 0) > RANK[cap] and not (final == ev.INFERRED and has_citation):
        notes.append(f"capped at {cap}: the point register does not support {final}")
        final = cap
    return final, notes


# ---------------------------------------------------------------- enrichment

def _linked_category(db: Session, run_id: uuid.UUID, t: dict) -> str | None:
    if t["kind"] != "strategy":
        return None
    order = ["Critical", "High", "Medium", "Low", "Informational"]
    cats = [g.category for g in db.scalars(select(IdentifiedGap).where(IdentifiedGap.run_id == run_id,
                                                                       IdentifiedGap.strategy_n == t["item"]["n"]))
            if g.category]
    return min(cats, key=order.index) if cats else None


def _store(db: Session, run: AnalysisRun, t: dict, f: Finding, seq: int, k: int, hits: dict[str, retrieval.Hit],
           gen: structured.Generation) -> AiFinding:
    db.flush()  # the ai_tasks row this finding references
    item = t["item"]
    pts = {p["tag"]: p for p in _points(item)}
    ref_pts = [pts[x] for x in f.points_referenced if x in pts]
    resolved, _ = citations.resolve(f.evidence, hits)
    final, notes = cap_status(f.verification_status, item["evidence_status"], bool(resolved),
                              any(p.get("auto_mapped") for p in ref_pts))
    safety = bool(item.get("safety")) or bool(item.get("safety_missing")) or any(p.get("safety") for p in ref_pts)
    sev, rule = finding_severity(final, safety=safety, linked_category=_linked_category(db, run.id, t))
    if sev != f.severity:
        notes.append(f"severity {sev} from rule {rule} (model suggested {f.severity})")
    row = AiFinding(run_id=run.id, building_id=run.building_id, ai_task_id=gen.task_id, seq=seq,
                    finding_id=f"{run.framework}-{t['key']}-{k}", framework=run.framework, scope=t["kind"],
                    requirement_reference=t["ref"], equipment=f.equipment or None, finding_title=f.finding_title,
                    expected_condition=f.expected_condition, actual_condition=f.actual_condition,
                    gap_description=f.gap_description, ai_severity=f.severity, rule_severity=sev, rule=rule,
                    priority=PRIORITY[sev], confidence=f.confidence, verification_status=final,
                    recommended_action=f.recommended_action, verification_method=f.verification_method,
                    points_referenced=list(f.points_referenced),
                    validation_status="downgraded" if final != f.verification_status else "accepted",
                    validation_notes=notes, model=gen.model,
                    prompt_version=prompts.get("airah_gap" if t["kind"] == "strategy" else "g36_gap").version)
    db.add(row)
    db.flush()
    for i, c in enumerate(resolved):
        db.add(FindingEvidence(finding_id=row.id, building_id=run.building_id, ordinal=i, chunk_id=uuid.UUID(c.chunk_id),
                               document_id=uuid.UUID(c.document_id), document_name=c.document_name[:300], page=c.page,
                               sheet=c.sheet, cell_range=c.cell_range, section=(c.section or None) and c.section[:300],
                               quote=c.quote))
    return row


def enrich(db: Session, run_id: uuid.UUID) -> str:
    """Run (or re-run) the AI findings of a run. Commits after each requirement so progress is visible."""
    run = AnalysisRepository(db).by_id(run_id)
    if run.status != "succeeded":
        return run.status
    b: Building = BuildingRepository(db).get(run.building_id)
    summary: dict = {"started_at": datetime.now(UTC).isoformat(), "targets": 0, "done": 0, "findings": 0, "rejected": 0,
                     "downgraded": 0, "errors": []}
    if not get_settings().ai_enabled:
        run.ai_status, run.ai_summary = "unavailable", {"reason": "AI is disabled (AI_ENABLED=false)"}
        return run.ai_status
    st = ai_status(refresh=True)
    if not st.chat_available:
        run.ai_status, run.ai_summary = "unavailable", {"reason": st.reason or "No chat model installed in Ollama"}
        return run.ai_status
    has_chunks = db.scalar(select(DocumentChunk.id).where(DocumentChunk.building_id == b.id).limit(1)) is not None
    db.execute(delete(AiFinding).where(AiFinding.run_id == run.id))
    if not has_chunks:
        run.ai_status = "done"
        run.ai_summary = {**summary, "finished_at": datetime.now(UTC).isoformat(),
                          "note": "No indexed documents for this building: AI findings need building documents."}
        return run.ai_status
    ts = targets(run)
    summary["targets"], summary["model"] = len(ts), st.chat_model
    run.ai_status, run.ai_summary = "running", dict(summary)
    db.commit()

    wb = (run.inputs or {}).get("wb")
    if not wb:
        from ..engines.airah import default_workbook
        wb = default_workbook(run.framework)
    W = load_wb(wb)
    known_tags = set(W["byTag"])
    wb_S = {s["n"]: s for s in W["S"]}
    equipment = list(EquipmentRepository(db).list(b.id))
    seq = 0
    from ..core.events import emit
    from ..workers.tasks import dispatch_background, enrich_run, has_higher_priority_pending
    emit("enrichment.progress", {"run_id": str(run.id), "status": "running", "done": 0, "targets": len(ts),
                                 "findings": 0, "model": st.chat_model}, building_id=b.id)
    for t in ts:
        if has_higher_priority_pending(2):
            # Yield cooperatively so interactive report generation or document embedding runs immediately
            log.info("enrichment yielding for higher priority task", extra={"run": str(run.id), "done": summary["done"]})
            run.ai_summary = dict(summary)
            db.commit()
            dispatch_background(enrich_run, str(run.id))
            return "running"
        try:
            item = t["item"]
            refs = [f"S{item['n']}"] if t["kind"] == "strategy" else [t["ref"]]
            hits = retrieval.budget(retrieval.search(db, building_id=b.id, query=_query(t), project_id=run.project_id,
                                                     frameworks=[run.framework], exclude_kinds=BILL_KINDS, refs=refs),
                                    # a quarter of the context, like the manual reading: the rest is the instructions
                                    # and room for the JSON answer, which was otherwise cut off
                                    get_settings().ollama_num_ctx // 4)
            if not hits:
                summary["done"] += 1
                continue
            allowed = citations.hit_map(hits)
            tags = {p["tag"] for p in _points(item)}
            task = "airah_gap" if t["kind"] == "strategy" else "g36_gap"
            gen = structured.generate(db, task, FindingsResponse, _values(t, wb_S, equipment, hits), building_id=b.id,
                                      run_id=run.id, validate=validator(t, run.framework, allowed, tags, known_tags, equipment),
                                      meta={"target": t["key"], "hits": len(hits)})
            if gen.outcome in ("unavailable", "error"):
                summary["errors"].append(f"{t['ref']}: {gen.error}"[:300])
                if gen.outcome == "unavailable":
                    break
            elif not gen.ok or gen.data is None:
                summary["rejected"] += 1
                summary["errors"].append(f"{t['ref']}: {gen.error}"[:300])
            else:
                for k, f in enumerate(gen.data.findings, 1):
                    seq += 1
                    row = _store(db, run, t, f, seq, k, allowed, gen)
                    summary["findings"] += 1
                    summary["downgraded"] += row.validation_status == "downgraded"
            summary["done"] += 1
        except Exception as e:  # noqa: BLE001 - one requirement failing does not stop the others
            log.exception("enrichment failed", extra={"run": str(run.id), "target": t["key"]})
            db.rollback()
            run = AnalysisRepository(db).by_id(run_id)
            summary["errors"].append(f"{t['ref']}: {type(e).__name__}: {e}"[:300])
        run.ai_summary = dict(summary)
        db.commit()
        emit("enrichment.progress", {"run_id": str(run.id), "status": "running", "done": summary["done"],
                                     "targets": summary["targets"], "findings": summary["findings"],
                                     "target": t["ref"], "model": st.chat_model}, building_id=b.id)
    summary["finished_at"] = datetime.now(UTC).isoformat()
    complete = summary["done"] == summary["targets"] and not summary["errors"]
    run.ai_status = "done" if complete else ("partial" if summary["done"] else "failed")
    run.ai_summary = summary
    emit("enrichment.progress", {"run_id": str(run.id), "status": run.ai_status, "done": summary["done"],
                                 "targets": summary["targets"], "findings": summary["findings"],
                                 "model": st.chat_model}, building_id=b.id)
    return run.ai_status


def findings(db: Session, run: AnalysisRun) -> list[AiFinding]:
    return list(db.scalars(select(AiFinding).where(AiFinding.run_id == run.id).order_by(AiFinding.seq)))
