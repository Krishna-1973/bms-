"""Detailed gap analysis (template gap-3.0): the compact layer-by-layer layout of the reference report (header and
scorecards, then design, system, subsystem, sensor and control with their evidence tables and gaps, then method and
final notes), one row per engine gap with its register ID, every evidence register complete, the document checks of
its HTML (each tampering is caught) and of its PDF (synthetic PDFs, so no browser is needed), NOT QUANTIFIED labels
without an energy baseline, supervisory AI never shown as ready while safety points are open, and the G36 report free
of AIRAH content. The executive report is not affected by any of it."""
from __future__ import annotations

import re
import uuid

import fitz
import pytest

from app.models import AnalysisRun, GeneratedReport, IdentifiedGap
from app.reports import pdf_validation, render, validation
from app.reports.detailed_gap_report import GAP_LAYERS, TEMPLATE_VERSION, gap_blocks
from app.services import analysis_service
from app.services.quantification import NOT_QUANTIFIED
from app.services.storage import get_storage

API = "/api/v1"
FONT = render.STATIC / "fonts" / "Inter-Regular.ttf"
GAP_HEAD = ["Gap", "Standard / design", "Observed", "Evidence", "Recommendation", "Value", "Priority"]


def _gap(client, bid: str, framework: str = "airah") -> dict:
    r = client.post(f"{API}/buildings/{bid}/reports/detailed-gap-analysis",
                    json={"framework": framework, "formats": ["html"], "ai_summary": False})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "ready", rep
    return rep


@pytest.fixture(scope="module")
def demo(client):
    b = client.post(f"{API}/demo").json()
    assert client.post(f"{API}/buildings/{b['id']}/analysis/airah", json={}).json()["status"] == "succeeded"
    rep = _gap(client, b["id"])
    html = client.get(f"{API}/reports/{rep['id']}/download").text
    return {"b": b, "rep": rep, "html": html}


@pytest.fixture(scope="module")
def partial(client):
    b = client.post(f"{API}/buildings", json={"name": "Partial Data House"}).json()
    assert client.post(f"{API}/buildings/{b['id']}/analysis/airah", json={}).json()["status"] == "succeeded"
    rep = _gap(client, b["id"])
    return {"b": b, "rep": rep, "html": client.get(f"{API}/reports/{rep['id']}/download").text}


def _R(db, rep: dict) -> dict:
    return analysis_service.results(db.get(AnalysisRun, uuid.UUID(rep["run_id"])))


def _block(html: str, k: str) -> str:
    m = re.search(rf'<section class="dimsec gblk" id="g-{k}">', html)
    nxt = re.search(r'<section class="dimsec gblk" id="g-', html[m.end():])
    return html[m.start():m.end() + (nxt.start() if nxt else len(html))]


# ---------------------------------------------------------------- structure

def test_blocks_follow_the_reference_order(demo):
    html = demo["html"]
    found = re.findall(r'<section class="dimsec gblk" id="g-([A-Za-z]+)"><div class="dimsec-h"><h3>(.*?)</h3>', html)
    assert [(k, t.replace("&amp;", "&")) for k, t in found] == gap_blocks(False)
    assert [k for k, _ in GAP_LAYERS] == ["D", "S", "B", "N", "C"]
    # one flowing document: no separate contents page, chapter dividers, cards or landscape sections
    for gone in ('class="gtoc"', 'class="gchap"', 'class="gdet', "landscape", 'class="rsec'):
        assert gone not in html, gone
    head = html.index('class="rep-head"')
    assert html.index('class="bh"') < head < html.index('class="gscores"') < html.index('id="g-D"')


def test_header_and_scorecards_show_the_engine_figures(db, demo):
    R, html = _R(db, demo["rep"]), demo["html"]
    text = validation.visible_text(html[:html.index('id="g-D"')])
    assert R["S"]["name"] in text and "Total value" in text and TEMPLATE_VERSION in text and "Sources:" in text
    assert render.View(R, None).money(R["totC"]) in text
    cards = re.findall(r'<div class="layer" data-k="([A-Z])" data-score="([\d.]+)">', html)
    assert [k for k, _ in cards] == ["D", "S", "B", "N", "C"]
    for k, s in cards:
        assert float(s) == pytest.approx(R["scores"][k])
        status = render.View.layer_status(R["scores"][k])[1]
        assert status in validation.visible_text(re.search(rf'data-k="{k}".*?</div></div>', html, re.S).group(0))


def test_every_table_has_a_header_and_fitting_columns(demo):
    tables = re.findall(r"<table\b.*?</table>", demo["html"], re.S)
    assert len(tables) >= 15
    for t in tables:
        assert "<thead>" in t, t[:120]
        cg = re.search(r"<colgroup>(.*?)</colgroup>", t, re.S)
        assert cg, t[:120]
        widths = [float(w) for w in re.findall(r"width:([\d.]+)%", cg.group(1))]
        assert abs(sum(widths) - 100) <= 1 and len(widths) == len(re.findall(r"<th\b", t)), widths


def test_each_layer_lists_its_gaps_once_with_the_register_id(db, demo):
    R, html = _R(db, demo["rep"]), demo["html"]
    seqs = [g.seq for g in db.query(IdentifiedGap).filter(IdentifiedGap.run_id == uuid.UUID(demo["rep"]["run_id"]))]
    rows = re.findall(r'<tr data-gap="([^"]+)">', html)
    assert sorted(rows) == sorted(f"AIRAH-G{s:03d}" for s in seqs) and len(rows) == len(R["gaps"])
    for k, _ in GAP_LAYERS:
        blk = _block(html, k)
        assert blk.count('<tr data-gap="') == sum(1 for g in R["gaps"] if g["layer"] == k), k
        if 'class="gt ggaps"' in blk:
            thead = re.search(r'<table class="gt ggaps">.*?</thead>', blk, re.S).group(0)
            assert [validation.visible_text(h).strip() for h in re.findall(r"<th[^>]*>(.*?)</th>", thead)] == GAP_HEAD


def test_gap_rows_carry_the_engine_fields(db, demo):
    R, html = _R(db, demo["rep"]), demo["html"]
    v = render.View(R, None)
    for i, g in enumerate(R["gaps"]):
        row = re.search(rf'<tr data-gap="AIRAH-G{i + 1:03d}">(.*?)</tr>', html, re.S).group(1)
        text = validation.visible_text(row)
        assert g["title"] in text and g["priority"] in text
        if g.get("cost", 0) > 0:
            assert v.money(g["cost"]) in text
        for lab in g["evidence"]:
            assert str(lab) in text


def test_evidence_registers_are_complete(db, demo):
    R = _R(db, demo["rep"])
    got = pdf_validation.register_rows(demo["html"])
    rs = [s for s in R["strat"] if s["status"] != "out"]
    assert got == {"logic": len(rs), "conflicts": len(R["conf"]), "domains": len(R["domScore"]),
                   "strategies": len(rs), "subsystems": len(R["subArr"]), "sensors": len(R["missSen"]),
                   "safety": len(R["safe"]), "loops": len(R["ctrl"]), "writes": len(R["wPts"]),
                   "assumptions": got.get("assumptions", 0)}


def test_stored_report_records_template_and_check_summary(demo):
    rep = demo["rep"]
    assert rep["template_version"] == TEMPLATE_VERSION
    v = rep["validation"]
    assert v["pdf_checked"] is False and v["failed"] == []
    rows = {r["id"]: r["result"] for r in v["summary"]}
    for cid in ("gap_sections", "gap_tables", "gap_register", "gap_points", "gap_demo_label", "gap_ai_readiness",
                "gap_placeholders", "gap_template_version", "gap_evidence"):
        assert rows[cid] == "PASS", cid
    assert {r["result"] for r in v["summary"]} <= {"PASS", "WARN"}


def test_executive_report_is_not_touched(client, demo):
    r = client.post(f"{API}/buildings/{demo['b']['id']}/reports/executive", json={"framework": "airah", "formats": ["html"]})
    rep = r.json()
    assert rep["template_version"] is None and "summary" not in rep["validation"]
    html = client.get(f"{API}/reports/{rep['id']}/download").text
    assert "gapr" not in html and "data-gap=" not in html and "data-reg=" not in html


def test_g36_report_keeps_to_its_framework(client):
    b = client.post(f"{API}/demo").json()
    assert client.post(f"{API}/buildings/{b['id']}/analysis/ashrae-g36", json={}).json()["status"] == "succeeded"
    rep = _gap(client, b["id"], "ashrae-g36")
    html = client.get(f"{API}/reports/{rep['id']}/download").text
    text = validation.visible_text(html)
    assert rep["validation"]["failed"] == []
    assert "G36 sequence clause readiness" in text and "G36 safety & alarm points" in text
    assert "AIRAH" not in text and "AI safety layer" not in text
    assert re.findall(r'<tr data-gap="([A-Z0-9]+)-G\d{3}">', html) and \
        set(re.findall(r'<tr data-gap="([A-Z0-9]+)-G\d{3}">', html)) == {"G36"}


# ---------------------------------------------------------------- tampering with the stored HTML

def _drop(pattern: str):
    return lambda h: re.sub(pattern, "", h, count=1, flags=re.S)


TAMPER = {
    "block removed": (_drop(r'<section class="dimsec gblk" id="g-B">.*?</section>'), "gap_sections"),
    "heading renamed": (lambda h: h.replace("<h3>Sensor effectiveness</h3>", "<h3>Sensors</h3>"), "gap_sections"),
    "gap row removed": (_drop(r'<tr data-gap="[^"]+">.*?</tr>'), "gap_register"),
    "gap row duplicated": (lambda h: re.sub(r'(<tr data-gap="[^"]+">.*?</tr>)', r"\1\1", h, count=1, flags=re.S),
                           "gap_register"),
    "register row removed": (lambda h: re.sub(r'(<tbody data-reg="writes">)<tr>.*?</tr>', r"\1", h, count=1, flags=re.S),
                             "gap_points"),
    "placeholder leaked": (lambda h: h.replace("</article>", "<p>Value: NaN</p></article>", 1), "gap_placeholders"),
    "unfilled template": (lambda h: h.replace("</article>", "<p>{{ v.total }}</p></article>", 1), "gap_placeholders"),
    "AI shown as ready": (lambda h: h.replace("Supervisory AI control: Not ready", "Supervisory AI control: Ready"),
                          "gap_ai_readiness"),
    "demo label removed": (lambda h: h.replace("Demonstration data", "Example").replace("DEMONSTRATION DATA", ""),
                           "gap_demo_label"),
    "table without header": (lambda h: h.replace("</article>", "<table><tr><td>x</td></tr></table></article>", 1),
                             "gap_tables"),
    "template version removed": (lambda h: h.replace(TEMPLATE_VERSION, "gap-x"), "gap_template_version"),
}


@pytest.mark.parametrize("case", list(TAMPER))
def test_tampering_is_caught(db, demo, case):
    rep = db.get(GeneratedReport, uuid.UUID(demo["rep"]["id"]))
    html = get_storage().get(rep.html_key).decode("utf-8")
    assert validation.run(db, rep, html)["failed"] == []
    tamper, check = TAMPER[case]
    bad = tamper(html)
    assert bad != html
    res = validation.run(db, rep, bad)
    assert res["status"] == "failed" and check in res["failed"], res["failed"]
    assert any(r["id"] == check and r["result"] == "FAIL" for r in res["summary"])


# ---------------------------------------------------------------- missing data is labelled, never zero

def test_partial_building_is_not_quantified(partial):
    html, text = partial["html"], validation.visible_text(partial["html"])
    assert partial["rep"]["validation"]["failed"] == []
    head = validation.visible_text(html[html.index('class="rep-head"'):html.index('class="gscores"')])
    assert NOT_QUANTIFIED in head
    for row in re.findall(r'<tr data-gap="[^"]+">(.*?)</tr>', html, re.S):
        assert not re.search(r"[£$€]\s?0\b", validation.visible_text(row))  # never shown as zero
    assert NOT_QUANTIFIED in validation.visible_text(_block(html, "final"))
    assert "Not ready" in text and "Supervisory AI control: Ready" not in text
    assert "Demonstration data" not in text


def test_ai_readiness_never_overstated():
    v = render.View.__new__(render.View)
    v.g3 = False
    v.R = {"safe": [{"tag": "AI-EN", "s": 2}, {"tag": "FIRE", "s": 0}, {"tag": "N/A", "s": 3}]}
    assert v.ai_readiness()[1] == "Not ready"
    v.R = {"safe": [{"tag": "AI-EN", "s": 2}, {"tag": "FIRE", "s": 1}]}
    cls, label, why = v.ai_readiness()
    assert label == "Conditional" and "1 is not verified" in why
    v.R = {"safe": [{"tag": "AI-EN", "s": 2}, {"tag": "FIRE", "s": 2}, {"tag": "X", "s": 3}]}
    assert v.ai_readiness()[1] == "Safety layer verified"


# ---------------------------------------------------------------- PDF checks (synthetic PDFs)

def _pdf(*, pages: int = 7, small: bool = False, blank: bool = False, clipped: bool = False, landscape: bool = False,
         wrong_numbers: bool = False, embedded: bool = True, demo: bool = False) -> bytes:
    """A PDF laid out like the report: running header, body text, "Page i of N" footer on every page."""
    doc = fitz.open()
    font = {"fontname": "inter", "fontfile": str(FONT)} if embedded else {"fontname": "helv"}
    A4 = fitz.paper_rect("a4")
    n = pages + (1 if blank else 0)
    for i in range(pages):
        land = landscape and i == 3
        p = doc.new_page(width=A4.height if land else A4.width, height=A4.width if land else A4.height)
        p.insert_text((40, 30), "Header", fontsize=8, **font)
        p.insert_text((50, 100), f"Section {i + 1}", fontsize=12, **font)
        p.insert_text((50, 130), "Table text.", fontsize=5 if small and i == 2 else 8, **font)
        if clipped and i == 4:
            p.insert_text((p.rect.width - 12, 150), "cut off text", fontsize=8, **font)
        if demo:
            p.insert_text((200, 400), "DEMONSTRATION DATA", fontsize=30, **font)
        num = i + (2 if wrong_numbers and i == 1 else 1)
        p.insert_text((p.rect.width - 90, p.rect.height - 20), f"Page {num} of {n}", fontsize=8, **font)
    if blank:
        doc.new_page()
    return doc.tobytes()


def _failed(pdf: bytes, **kw) -> set[str]:
    return {c.id for c in pdf_validation.pdf_checks(pdf, is_demo=kw.get("is_demo", False),
                                                    page_count=kw.get("page_count")) if not c.ok}


def test_pdf_checks_pass_a_well_formed_document():
    assert _failed(_pdf(), page_count=7) == set()


@pytest.mark.parametrize(("kw", "check"), [
    ({"small": True}, "pdf_min_font"),
    ({"blank": True}, "pdf_blank"),
    ({"clipped": True}, "pdf_clipped"),
    ({"landscape": True}, "pdf_orientation"),
    ({"wrong_numbers": True}, "pdf_numbering"),
    ({"embedded": False}, "pdf_fonts"),
])
def test_pdf_checks_catch_layout_defects(kw, check):
    assert check in _failed(_pdf(**kw))


def test_pdf_checks_page_count_and_demo_label():
    assert "pdf_pages" in _failed(_pdf(), page_count=3)
    assert "pdf_demo_label" in _failed(_pdf(), is_demo=True)
    assert "pdf_demo_label" not in _failed(_pdf(demo=True), is_demo=True)
    assert _failed(b"not a pdf") == {"pdf_readable"}
