"""Real PDFs of the report pair (Chromium, else WeasyPrint; skipped when neither runs here): selectable text, page counts,
running header and "Page X of Y" footer on every page, embedded fonts, every section heading, no clipped table, charts,
and the same headline figures in both reports."""
from __future__ import annotations

import io
import re

import fitz
import pdfplumber
import pytest

from app.reports import render
from app.reports.detailed_gap_report import TEMPLATE_VERSION, gap_blocks
from app.reports.pdf_validation import MIN_FONT_PT

pytestmark = pytest.mark.pdf

API = "/api/v1"
EXEC_HEADINGS = ["Bottom line", "Effectiveness by layer", "Implementation roadmap", "Top 5 actions", "Decisions requested",
                 "Safety requirements", "Required engineering approvals", "Financial assumptions", "Limitations",
                 "Key references", "Conclusion"]
GAP_TABLES = ["Strategy logic completeness", "Write conflicts & arbitration", "Domain delivery", "Strategy readiness",
              "Coverage by subsystem", "All missing sensors", "AI safety layer", "Closed-loop check (control strategies)",
              "Write points", "Assumptions", "Limitations", "Recommended next steps"]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


@pytest.fixture(scope="module")
def pair(client):
    from app.core.config import get_settings
    s = get_settings()
    before = s.pdf_engine
    s.pdf_engine = "auto"
    try:
        engine = render.pdf_engine()
        if engine is None:
            pytest.skip("No PDF engine: install Chromium (python -m playwright install chromium) or WeasyPrint's libraries")
        b = client.post(f"{API}/demo").json()
        assert client.post(f"{API}/buildings/{b['id']}/analysis/airah", json={}).json()["status"] == "succeeded"
        r = client.post(f"{API}/buildings/{b['id']}/reports/pair",
                        json={"framework": "airah", "formats": ["html", "pdf"], "ai_summary": False})
        assert r.status_code == 201, r.text
        out = {"engine": engine, "building": b}
        for kind, rep in (("exec", r.json()["executive"]), ("gap", r.json()["detailed_gap"])):
            assert rep["pdf_available"] and not rep["pdf_error"], rep
            data = client.get(f"{API}/reports/{rep['id']}/download", params={"format": "pdf"}).content
            with pdfplumber.open(io.BytesIO(data)) as doc:
                pages = [p.extract_text() or "" for p in doc.pages]
            out[kind] = {"rep": rep, "data": data, "pages": pages, "text": _norm(" ".join(pages))}
        yield out
    finally:
        s.pdf_engine = before


def test_both_pdfs_are_real_a4_documents(pair):
    # the detailed gap analysis is a compact document (the reference is 7 pages); continuation pages only for data
    for kind, lo, hi in (("exec", 3, 6), ("gap", 5, 12)):
        p = pair[kind]
        assert p["data"].startswith(b"%PDF")
        assert p["rep"]["pdf_engine"] == pair["engine"] and p["rep"]["page_count"] == len(p["pages"])
        assert lo <= len(p["pages"]) <= hi, (kind, len(p["pages"]))
        doc = fitz.open(stream=p["data"], filetype="pdf")
        for page in doc:
            w, h = sorted((page.rect.width, page.rect.height))
            assert abs(w - 595) < 2 and abs(h - 842) < 2  # A4
            if kind == "gap":
                assert page.rect.height > page.rect.width  # portrait only


def test_text_is_selectable_with_building_and_report_type(pair):
    name = _norm(pair["building"]["name"])
    assert name in _norm(pair["exec"]["pages"][0]) and "executive report" in _norm(pair["exec"]["pages"][0])
    assert name in _norm(pair["gap"]["pages"][0]) and "detailed gap analysis" in _norm(pair["gap"]["pages"][0])


def test_header_and_page_x_of_y_on_every_page(pair):
    for kind in ("exec", "gap"):
        pages = pair[kind]["pages"]
        n = len(pages)
        for i, t in enumerate(pages, 1):
            t = _norm(t)
            assert f"page {i} of {n}" in t, (kind, i)
            assert "confidential" in t, (kind, i)
            if pair["engine"] == "chromium":
                assert _norm(pair["building"]["name"]) in t and "airah da28" in t, (kind, i)


def test_fonts_are_embedded(pair):
    for kind in ("exec", "gap"):
        doc = fitz.open(stream=pair[kind]["data"], filetype="pdf")
        fonts = {f for page in doc for f in page.get_fonts()}
        assert fonts
        not_embedded = [f[3] for f in fonts if f[1] in ("", "n/a")]
        assert not_embedded == [], not_embedded
        assert not [f[3] for f in fonts if f[2] == "Type3"]  # outlines, not bitmaps
        names = " ".join(f[3] for f in fonts)
        assert "Inter" in names and "Poppins" in names


def test_every_section_heading_is_present(pair):
    heads = [t for _, t in gap_blocks(False)] + GAP_TABLES
    missing = [t for t in heads if _norm(t) not in pair["gap"]["text"]]
    assert missing == []
    missing = [t for t in EXEC_HEADINGS if _norm(t) not in pair["exec"]["text"]]
    assert missing == []


def test_gap_report_flows_without_contents_or_chapter_pages(pair):
    """One flowing document like the reference: the header, scorecards and design layer start on page 1; there is no
    contents page and no page holding only a heading."""
    first = _norm(pair["gap"]["pages"][0])
    for t in ("total value", "design", "control", "design effectiveness", "strategy logic completeness"):
        assert t in first, t
    assert not any(_norm(p).startswith("contents") for p in pair["gap"]["pages"])
    doc = fitz.open(stream=pair["gap"]["data"], filetype="pdf")
    for i, page in enumerate(doc, 1):
        body = [w for w in page.get_text("words") if 50 < w[1] < page.rect.height - 45
                and w[4] not in ("DEMONSTRATION", "DATA")]
        assert len(body) > 40, f"page {i} is nearly empty"


def test_no_shrunk_text_and_no_blank_page(pair):
    """Readable sizes are kept (table text, headers and chips are the smallest at 7 pt); no page is empty."""
    doc = fitz.open(stream=pair["gap"]["data"], filetype="pdf")
    for i, page in enumerate(doc, 1):
        sizes = [s["size"] for b in page.get_text("dict")["blocks"] for line in b.get("lines", [])
                 for s in line["spans"] if s["text"].strip()]
        assert sizes and min(sizes) >= MIN_FONT_PT - 0.05, (i, min(sizes or [0]))
        body = [w for w in page.get_text("words") if 50 < w[1] < page.rect.height - 45 and w[4] not in ("DEMONSTRATION", "DATA")]
        assert body, f"page {i} has no content"


def test_stored_gap_report_passes_its_pdf_checks(pair):
    v = pair["gap"]["rep"]["validation"]
    assert v["pdf_checked"] is True and pair["gap"]["rep"]["template_version"] == TEMPLATE_VERSION
    bad = [r for r in v["summary"] if r["result"] == "FAIL"]
    assert bad == []
    ids = {r["id"] for r in v["summary"]}
    assert {"pdf_numbering", "pdf_orientation", "pdf_min_font", "pdf_blank", "pdf_clipped", "pdf_fonts",
            "pdf_demo_label", "gap_sections", "gap_register", "gap_points"} <= ids
    assert "summary" not in pair["exec"]["rep"]["validation"] and pair["exec"]["rep"]["template_version"] is None


def test_nothing_is_clipped_at_the_page_edge(pair):
    """Every character lies inside the 12 mm side margins of its page (portrait or landscape): a table wider than the
    page would push text past them, and text past the page edge would be cut off."""
    side = 12 / 25.4 * 72 - 2
    for kind in ("exec", "gap"):
        with pdfplumber.open(io.BytesIO(pair[kind]["data"])) as doc:
            for n, page in enumerate(doc.pages, 1):
                out = [c["text"] for c in page.chars if c["x0"] < side or c["x1"] > page.width - side]
                assert out == [], (kind, n, "".join(out)[:80])


def test_copied_text_keeps_every_character(pair):
    """No glyph without a Unicode mapping (they extract as private-use code points and break copy and search)."""
    for kind in ("exec", "gap"):
        assert not re.findall(r"[\ue000-\uf8ff]", pair[kind]["text"]), kind


def test_charts_are_drawn(pair):
    doc = fitz.open(stream=pair["exec"]["data"], filetype="pdf")
    page = next(p for p in doc if "forecasted net savings" in _norm(p.get_text()))
    assert len(page.get_drawings()) > 20  # the forecast chart and bars are vector paths


def test_both_reports_show_the_same_headline_figures(pair):
    ex, gap = pair["exec"], pair["gap"]
    assert ex["rep"]["kpis"] == gap["rep"]["kpis"]
    k = ex["rep"]["kpis"]
    overall = f"{k['overall']:g}/100"
    assert overall in ex["text"] and overall in gap["text"]
    full = f"{round(k['savings']):,}"
    assert full in gap["text"].replace("\u202f", ",")
    assert f"£{round(k['savings'] / 1000)}k" in ex["text"]


def test_pdf_preview_matches_the_stored_layout(client, pair):
    bid = pair["building"]["id"]
    r = client.get(f"{API}/buildings/{bid}/reports/preview.pdf", params={"framework": "airah", "kind": "executive"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("inline")
    assert r.content.startswith(b"%PDF") and int(r.headers["x-page-count"]) == pair["exec"]["rep"]["page_count"]
    with pdfplumber.open(io.BytesIO(r.content)) as doc:
        assert "preview (not stored)" in _norm(doc.pages[0].extract_text() or "")
