"""Automated checks run on a rendered report before its files are stored. A failed critical check blocks approval.

The report carries a machine-readable data block (building, framework, runs, figures, documents, findings); the checks
compare it and the visible text with the database. Checks are deterministic; none uses the AI."""
from __future__ import annotations

import html as htmllib
import json
import re
import uuid
from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai.citations import quote_in
from ..engines import evidence_status as ev
from ..models import AiFinding, AnalysisResult, AnalysisRun, Building, BuildingDocument, DocumentChunk, GeneratedReport
from ..services import quantification
from ..services.quantification import NOT_QUANTIFIED

DATA_ID = "bvd-report-data"
_BLOCK = re.compile(r'<script type="application/json" id="' + DATA_ID + r'">(.*?)</script>', re.S)
# a money figure: a symbol and a number with k/M, or a grouped number; a per-m² rate (the platform fee) is a project assumption
_MONEY = re.compile(r"(?:A\$|NZ\$|US\$|[£€$])\s?\d[\d,.]*\s?(?:k|M|m|bn)\b|(?:A\$|NZ\$|US\$|[£€$])\s?\d{1,3}(?:,\d{3})+")
_PER_AREA = re.compile(r"\S*/m²\S*")
_COMPLIANCE = re.compile(r"\b(compliant|complies|in compliance with|fully compliant|certified|meets? (?:all )?the requirements)\b", re.I)
_NEGATION = re.compile(r"\b(not|no|never|cannot|can't|without|unless|until|before|does not|do not|nor|n't|claim)\b", re.I)


@dataclass
class Check:
    id: str
    label: str
    critical: bool
    ok: bool
    detail: str = ""


def data_block(payload: dict) -> str:
    """The JSON block embedded in the report (inert: browsers and WeasyPrint do not execute it)."""
    js = json.dumps(payload, default=str, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/json" id="{DATA_ID}">{js}</script>'


def read_block(html: str) -> dict | None:
    m = _BLOCK.search(html)
    if not m:
        return None
    try:
        return json.loads(m.group(1).replace("<\\/", "</"))
    except json.JSONDecodeError:
        return None


def visible_text(html: str) -> str:
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", htmllib.unescape(t))


def _close(a: object, b: object, tol: float = 0.5) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return abs(float(a) - float(b)) <= tol  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


KPI_KEYS = ("overall", "energy_spend", "savings", "net_saving", "kwh_saved", "npv", "forecast_net", "carbon_t",
            "gap_count")


def kpi_differences(kpis: dict, companion: dict, ar: AnalysisRun | None) -> list[str]:
    """Headline figures of a report that differ from its companion report or from the stored analysis result. Reports
    rendered before figures were recorded (no kpis) are not compared."""
    if not kpis:
        return []
    out = []
    if companion:
        for k in KPI_KEYS:
            if not _close(kpis.get(k), companion.get(k), 0.01):
                out.append(f"{k}: {kpis.get(k)} vs companion {companion.get(k)}")
        if kpis.get("quantified") != companion.get("quantified"):
            out.append("quantified differs from the companion report")
        sc, csc = kpis.get("scores") or {}, companion.get("scores") or {}
        out += [f"score {k}: {sc.get(k)} vs companion {csc.get(k)}" for k in sorted(set(sc) | set(csc))
                if not _close(sc.get(k), csc.get(k), 0.01)]
    res = ar.result if ar is not None else None
    if res is not None:
        if not _close(res.overall, kpis.get("overall"), 0.5):
            out.append(f"overall: {kpis.get('overall')} vs stored {res.overall}")
        out += [f"score {k}: {(kpis.get('scores') or {}).get(k)} vs stored {v}" for k, v in (res.scores or {}).items()
                if not _close(v, (kpis.get("scores") or {}).get(k), 0.01)]
        if kpis.get("quantified") and res.annual_savings is not None \
                and not _close(res.annual_savings, kpis.get("savings"), 1.0):
            out.append(f"savings: {kpis.get('savings')} vs stored {res.annual_savings}")
    return out


def compliance_claims(text: str) -> list[str]:
    """Sentences that claim compliance or certification without a negation (e.g. 'does not claim compliance' passes)."""
    out = []
    for s in re.split(r"(?<=[.!?])\s+", text):
        if _COMPLIANCE.search(s) and not _NEGATION.search(s):
            out.append(s.strip()[:200])
    return out


def _basis_evidence(db: Session, ar: AnalysisRun, res: dict) -> dict:
    """The evidence block of a run, computed as the report computes it (a run does not store it until later)."""
    from ..repositories import ExtractedDataRepository, MappingRepository
    from ..services.evidence import evidence_basis
    mappings = {m.tag: {"s": m.status, "method": m.method, "auto": m.auto}
                for m in MappingRepository(db).for_framework(ar.building_id, ar.framework)}
    facts = [{"field": f.field, "confidence": f.confidence, "verification_status": f.verification_status, "page": f.page,
              "method": f.method} for f in ExtractedDataRepository(db).for_building(ar.building_id)]
    return evidence_basis(ar.inputs or {}, res, mappings, facts)


def run(db: Session, rep: GeneratedReport, html: str, pdf: bytes | None = None) -> dict:
    """The checks of a rendered report; for the detailed gap analysis also its document checks (and those of its PDF
    when given)."""
    checks: list[Check] = []
    warnings: list[Check] = []

    def add(cid: str, label: str, ok: bool, detail: str = "", critical: bool = True) -> None:
        (checks if critical else warnings).append(Check(cid, label, critical, ok, detail))

    b = db.get(Building, rep.building_id)
    block = read_block(html)
    text = visible_text(html)
    add("data_block", "Report data block present", block is not None, "" if block else "The report has no data block")
    block = block or {}
    runs = block.get("runs") or []

    # 1 building identity
    ok = bool(b) and block.get("building_id") == str(rep.building_id) and (b.name in text if b else False)
    add("building", "Building name and ID", ok, "" if ok else "Building ID in the report does not match, or the name is not shown")

    # 2 framework
    expected = ["AIRAH", "G36"] if rep.framework == "BOTH" else [rep.framework]
    fws = [r.get("framework") for r in runs]
    ok = block.get("framework") == rep.framework and sorted(fws) == sorted(expected)
    add("framework", "Framework", ok, "" if ok else f"Report is {rep.framework}; data block has {fws}")

    # 10 no cross-building data, and the runs exist
    db_runs: dict[str, AnalysisRun] = {}
    for r in runs:
        try:
            ar = db.get(AnalysisRun, uuid.UUID(str(r.get("run_id"))))
        except ValueError:
            ar = None
        if ar is not None:
            db_runs[str(ar.id)] = ar
    bad = [rid for rid, ar in db_runs.items() if ar.building_id != rep.building_id]
    missing = [r.get("run_id") for r in runs if str(r.get("run_id")) not in db_runs]
    ok = not bad and not missing
    add("same_building", "No data from another building", ok,
        "" if ok else f"Runs from another building or unknown: {(bad + missing)[:3]}")

    # 6 / 7 scores and savings match the stored analysis result
    score_err, sav_err, label_err = [], [], []
    for r in runs:
        ar = db_runs.get(str(r.get("run_id")))
        res = db.scalar(select(AnalysisResult).where(AnalysisResult.run_id == ar.id)) if ar else None
        if res is None:
            score_err.append(f"{r.get('framework')}: no stored result")
            continue
        if res.overall != r.get("overall") or any(not _close(res.scores.get(k), (r.get("scores") or {}).get(k), 0.01)
                                                  for k in res.scores):
            score_err.append(f"{r.get('framework')}: report {r.get('overall')} vs stored {res.overall}")
        if r.get("quantified"):
            if not _close(res.annual_savings, r.get("annual_savings"), 1.0):
                sav_err.append(f"{r.get('framework')}: report {r.get('annual_savings')} vs stored {res.annual_savings}")
        elif NOT_QUANTIFIED not in text:
            label_err.append(f"{r.get('framework')}: savings not quantified but the report has no {NOT_QUANTIFIED} label")
        if ar is not None and ar.input_fingerprint != r.get("fingerprint"):
            score_err.append(f"{r.get('framework')}: analysis version differs from the stored run")
    add("scores", "Scores match the analysis", not score_err, "; ".join(score_err[:3]))
    add("savings", "Savings match the analysis", not sav_err, "; ".join(sav_err[:3]))
    add("missing_labelled", "Missing values labelled", not label_err, "; ".join(label_err[:3]))

    # 3 source documents exist, belong to the building, checksum unchanged
    doc_err = []
    for d in block.get("documents") or []:
        try:
            row = db.get(BuildingDocument, uuid.UUID(str(d.get("id"))))
        except ValueError:
            row = None
        if row is None or row.building_id != rep.building_id:
            doc_err.append(f"{d.get('name')}: not a document of this building")
        elif d.get("sha256") and row.sha256 != d.get("sha256"):
            doc_err.append(f"{d.get('name')}: file changed since the report")
    add("documents", "Source documents exist", not doc_err, "; ".join(doc_err[:3]))

    # 4 / 5 citations traceable and findings reference valid requirements
    cite_err, ref_err = [], []
    fids = []
    for x in block.get("findings") or []:
        try:
            fids.append(uuid.UUID(str(x)))
        except ValueError:
            cite_err.append(f"bad finding id {x}")
    rows = db.scalars(select(AiFinding).where(AiFinding.id.in_(fids))).all() if fids else []
    if len(rows) != len(fids):
        cite_err.append("a finding in the report no longer exists")
    for f in rows:
        if f.building_id != rep.building_id or str(f.run_id) not in db_runs:
            cite_err.append(f"{f.finding_id}: belongs to another building or analysis")
            continue
        E = db_runs[str(f.run_id)].evidence or {}
        refs = {f"OEH #{s['n']}" for s in E.get("strategies", [])} | {c.get("ref") for c in E.get("clauses", [])}
        refs |= {c.get("id") for c in E.get("clauses", [])}
        if f.requirement_reference not in refs:
            ref_err.append(f"{f.finding_id}: {f.requirement_reference} is not a requirement of this analysis")
        for e in f.evidence:
            if e.chunk_id is None:
                cite_err.append(f"{f.finding_id}: citation without a source chunk")
                continue
            ch = db.get(DocumentChunk, e.chunk_id)
            if ch is None or ch.building_id != rep.building_id or not quote_in(e.quote, ch.text):
                cite_err.append(f"{f.finding_id}: quote not found in {e.document_name}")
    add("citations", "Citations traceable to source documents", not cite_err, "; ".join(cite_err[:3]))
    add("finding_refs", "Findings reference valid requirements", not ref_err, "; ".join(ref_err[:3]))

    # 9 unverified evidence identified as such
    unv = sum(int(((db_runs.get(str(r.get("run_id"))) or AnalysisRun()).evidence or {}).get("points", {})
                  .get(ev.MAPPED_UNVERIFIED, 0) or 0) for r in runs)
    ok = unv == 0 or ev.LABEL[ev.MAPPED_UNVERIFIED].lower() in text.lower()
    add("unverified", "Unverified evidence identified", ok,
        "" if ok else f"{unv} mapped-but-unverified points are not labelled as such")

    # 11 no unsupported compliance claims
    claims = compliance_claims(text)
    add("compliance", "No unsupported compliance claims", not claims, "; ".join(claims[:2]))

    # 12 executive and detailed reports share the analysis version
    if rep.kind in ("executive", "detailed_gap"):
        other = "detailed_gap" if rep.kind == "executive" else "executive"
        comp = db.scalars(select(GeneratedReport).where(
            GeneratedReport.project_id == rep.project_id, GeneratedReport.framework == rep.framework,
            GeneratedReport.kind == other, GeneratedReport.status == "ready")
            .order_by(GeneratedReport.version.desc())).first()
        if comp is None:
            add("same_version", "Executive and detailed reports share the analysis version", True,
                f"No {other.replace('_', ' ')} report yet; generate it from the same analysis before issuing both.",
                critical=False)
        else:
            ok = comp.data_version == rep.data_version
            add("same_version", "Executive and detailed reports share the analysis version", ok,
                "" if ok else f"The latest {other.replace('_', ' ')} report (v{comp.version}) was rendered from a different "
                              "analysis version; regenerate it.")
        # 13 / 14 the pair is rendered from one run, and shows the same headline figures
        if comp is None:
            add("same_snapshot", "Executive and detailed reports use the same analysis run", True,
                f"No {other.replace('_', ' ')} report yet.", critical=False)
        else:
            ok = comp.run_id == rep.run_id
            add("same_snapshot", "Executive and detailed reports use the same analysis run", ok,
                "" if ok else f"The latest {other.replace('_', ' ')} report (v{comp.version}) was rendered from run "
                              f"{str(comp.run_id)[:8]}, this one from {str(rep.run_id)[:8]}; generate both from one run.")
        diffs = kpi_differences(rep.kpis or {}, (comp.kpis or {}) if comp is not None else {},
                                db_runs.get(str(rep.run_id)))
        add("kpi_consistency", "Headline figures match the analysis result" +
            (" and the companion report" if comp is not None and comp.kpis else ""), not diffs, "; ".join(diffs[:4]))

    # stop gates (D13): no money without a tariff, nothing "not stated" that a source gives, no value on an N/A strategy,
    # no AI finding without evidence
    money_err, na_err, stated_err = [], [], []
    for r in runs:
        ar = db_runs.get(str(r.get("run_id")))
        res = (ar.result.results if ar is not None and ar.result is not None else None) or {}
        if res.get("rows") and ar is not None and not quantification.tariff_known(res, _basis_evidence(db, ar, res)):
            hits = _MONEY.findall(_PER_AREA.sub("", text))
            if hits:
                money_err.append(f"{r.get('framework')}: no tariff, but the report shows {hits[0].strip()}")
        for s in res.get("strat") or []:
            if s.get("status") in ("na", "out") and any((s.get(k) or 0) > 0 for k in ("cost", "kwh", "gkwh", "wkl")):
                na_err.append(f"#{s.get('n')} is {s.get('status')} but has a value")
    add("tariff_gate", "No money figures without a tariff", not money_err, "; ".join(money_err[:2]))
    add("na_gate", "No value on a not-applicable strategy", not na_err, "; ".join(na_err[:3]))
    if b is not None and rep.kind in ("executive", "detailed_gap"):
        from ..document_processing.energy_report import energy_report_facts
        from ..document_processing.manual import schedule_text
        for d in db.scalars(select(BuildingDocument).where(BuildingDocument.building_id == rep.building_id,
                                                           BuildingDocument.kind == "electricity_bill")):
            addr = energy_report_facts("\n".join(d.pages or [])).get("address")
            if addr and addr.lower() not in text.lower():
                stated_err.append(f"the location ({addr}) is in {d.original_filename or 'a document'} but not in the report")
                break
        if b.profile is not None and schedule_text(b.profile.manual_text or "") and "Operating hours" not in text:
            stated_err.append("the manual gives a run schedule but the report does not show operating hours")
    add("stated_gate", "Nothing 'not stated' that a source gives", not stated_err, "; ".join(stated_err[:3]))
    no_ev = [f.finding_id for f in rows if not f.evidence]
    add("finding_evidence", "Every finding has supporting evidence", not no_ev, ", ".join(no_ev[:3]))

    # warnings: AI content that could not be produced
    for k, blk in (rep.narratives or {}).items():
        if isinstance(blk, dict) and blk.get("status") != "ok":
            add(f"narrative_{k}", f"AI narrative '{k}'", False, blk.get("reason") or "not generated", critical=False)
    for r in runs:
        ar = db_runs.get(str(r.get("run_id")))
        # the energy cost is a default tariff when neither the bills nor the manual give a cost or a rate
        res = ar.result.results if ar is not None and ar.result is not None else {}
        cs = (res or {}).get("costSrc") or {}
        if cs and not cs.get("bills") and not cs.get("manual"):
            add(f"tariff_{r.get('framework')}", f"Energy tariff ({r.get('framework')})", False,
                "No tariff in the bills or the manual: energy cost is unpriced (TARIFF NEEDED). "
                "Enter the tariff in Site settings before issuing.", critical=False)
        if ar is not None and ar.ai_status not in ("done",):
            add(f"ai_findings_{r.get('framework')}", f"AI findings ({r.get('framework')})", False,
                f"AI enrichment status: {ar.ai_status}" + (f" — {(ar.ai_summary or {}).get('reason')}"
                                                          if (ar.ai_summary or {}).get("reason") else ""), critical=False)

    if rep.kind == "detailed_gap":
        for c in _gap_checks(db, rep, html, block, b, db_runs.get(str(rep.run_id)), pdf):
            (checks if c.critical else warnings).append(c)

    failed = [c for c in checks if not c.ok]
    status = "failed" if failed else "warnings" if any(not w.ok for w in warnings) else "passed"
    out = {"status": status, "checks": [asdict(c) for c in checks], "warnings": [asdict(w) for w in warnings],
           "failed": [c.id for c in failed]}
    if rep.kind == "detailed_gap":
        from .pdf_validation import summary
        out["summary"] = summary(out["checks"], out["warnings"])
        out["pdf_checked"] = pdf is not None
    return out


def _gap_checks(db: Session, rep: GeneratedReport, html: str, block: dict, b: Building | None, ar: AnalysisRun | None,
                pdf: bytes | None) -> list[Check]:
    """Document checks of the detailed gap analysis: structure and registers against the run, then its PDF."""
    from ..models import IdentifiedGap
    from ..services import analysis_service
    from . import pdf_validation

    E = (ar.evidence if ar is not None else None) or {}
    fw = E.get("framework") or (ar.framework if ar is not None else "")
    seqs = db.scalars(select(IdentifiedGap.seq).where(IdentifiedGap.run_id == ar.id)).all() if ar else []
    uuids = [uuid.UUID(u) for u in block.get("findings") or []]
    fids = db.scalars(select(AiFinding.finding_id).where(AiFinding.id.in_(uuids))).all() if uuids else []
    gap_ids = [f"{fw}-G{s:03d}" for s in sorted(seqs)] + list(fids)
    R = analysis_service.results(ar) if ar is not None else None
    registers: dict[str, int] = {}
    if R:
        rs = [s for s in R["strat"] if s["status"] != "out"]
        registers = {"logic": len(rs), "strategies": len(rs), "domains": len(R["domScore"]),
                     "subsystems": len(R["subArr"]), "sensors": len(R["missSen"]), "safety": len(R["safe"]),
                     "loops": len(R["ctrl"]), "writes": len(R["wPts"]), "conflicts": len(R["conf"])}
        if ar is not None and ar.framework == "G36" and R.get("g36"):
            registers["clauses"] = len(R["g36"]["secs"]) + 1  # the sections and the total row
    safety_open = [x["tag"] for x in (R or {}).get("safe") or [] if x.get("s") in (0, 1)]
    demo = bool(b and b.is_demo)
    out = pdf_validation.html_checks(html, gap_ids=gap_ids, registers=registers, is_demo=demo, safety_open=safety_open)
    if pdf is not None:
        out += pdf_validation.pdf_checks(pdf, is_demo=demo, page_count=rep.page_count)
    return out
