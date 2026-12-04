"""Document reading and indexing: DOCX, text, worksheets with cell references, PDF pages without text (OCR or listed as
unreadable), chunk boundaries, the upload pipeline, building-isolated retrieval and embedding with the Ollama test
double."""
from __future__ import annotations

import io
import uuid

import pytest
from sqlalchemy import func, select

from app.ai import retrieval
from app.document_intelligence import chunker, pipeline
from app.document_intelligence.extract import Segment, Table, extract_docx, extract_pdf, extract_text, extract_workbook
from app.models import BuildingDocument, DocumentChunk
from app.processors import ocr

API = "/api/v1"
FD_TEXT = ("5.16 Air handling unit sequences\n\n"
           "The supply air temperature setpoint for AHU-1 is reset between limits based on zone cooling requests.\n\n"
           "5.16.2 Static pressure reset\n\n"
           "The duct static pressure setpoint is reset using trim and respond logic.\n")


def _docx() -> bytes:
    import docx
    d = docx.Document()
    d.core_properties.title = "AHU-1 functional description"
    d.add_heading("Supply air temperature", level=1)
    d.add_paragraph("The SAT setpoint is reset by zone demand.")
    d.add_heading("Interlocks", level=1)
    d.add_paragraph("The freeze stat stops the supply fan.")
    t = d.add_table(rows=2, cols=3)
    for i, v in enumerate(("Tag", "Description", "Type")):
        t.cell(0, i).text = v
    for i, v in enumerate(("AI-SAT", "Supply air temperature", "AI")):
        t.cell(1, i).text = v
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _xlsx() -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Points"
    rows = [("Tag", "Description", "Type"), ("AI-SAT", "Supply air temp", "AI"), ("AO-CHWV", "CHW valve", "AO")]
    for r, row in enumerate(rows, start=3):
        for c, v in enumerate(row, start=2):
            ws.cell(row=r, column=c, value=v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf(pages: list[str]) -> bytes:
    import pymupdf
    doc = pymupdf.open()
    for text in pages:
        p = doc.new_page()
        if text:
            p.insert_text((72, 72), text, fontsize=11)
    return doc.tobytes()


# ---------------------------------------------------------------- extraction

def test_docx_sections_and_tables():
    ex = extract_docx(_docx(), "fd.docx")
    assert ex.title == "AHU-1 functional description"
    secs = {s.section for s in ex.segments}
    assert {"Supply air temperature", "Interlocks"} <= secs
    freeze = next(s for s in ex.segments if "freeze stat" in s.text)
    assert freeze.section == "Interlocks"
    assert ex.tables[0].rows == [["Tag", "Description", "Type"], ["AI-SAT", "Supply air temperature", "AI"]]


def test_text_numbered_headings_become_sections():
    ex = extract_text(FD_TEXT.encode(), "fd.txt")
    reset = next(s for s in ex.segments if "trim and respond" in s.text)
    assert reset.section == "5.16.2 Static pressure reset"


def test_worksheet_keeps_sheet_and_cell_references():
    ex = extract_workbook(_xlsx(), "points.xlsx")
    t = ex.tables[0]
    assert t.sheet == "Points" and t.cell_range == "B3:D5"
    chunks = chunker.chunk_table(t)
    assert chunks[0].sheet == "Points" and chunks[0].cell_range == "B4:D5"
    assert chunks[0].text.startswith("| Tag | Description | Type |")


def test_pdf_page_without_text_is_unreadable_when_ocr_unavailable():
    assert not ocr.available()  # OCR_ENABLED=false in the test environment
    ex = extract_pdf(_pdf(["Supply air temperature reset sequence for AHU-1 described on this page.", ""]))
    assert ex.page_count == 2 and ex.unreadable_pages == [2] and not ex.ocr_pages
    assert "could not be read" in ex.warnings[0] and "OCR is not available" in ex.warnings[0]
    assert all(s.page == 1 for s in ex.segments)  # nothing is invented for page 2


def test_scanned_page_is_ocrd(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "ocr_enabled", True)
    if not ocr.available():
        pytest.skip("Tesseract is not installed")
    import pymupdf
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (1700, 300), "white")
    try:
        font = ImageFont.truetype("arial.ttf", 64)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((40, 100), "SUPPLY AIR TEMPERATURE RESET", fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = pymupdf.open()
    doc.new_page().insert_image(pymupdf.Rect(36, 36, 576, 136), stream=buf.getvalue())
    ex = extract_pdf(doc.tobytes())
    assert ex.ocr_pages == [1] and "SUPPLY AIR" in ex.pages[0].upper()
    assert ex.segments[0].source == "ocr"


# ---------------------------------------------------------------- chunking

def test_chunks_never_cross_pages_and_overlap():
    sentence = "The chilled water supply temperature is reset upward when valve positions are low. "
    segs = [Segment(text=sentence * 120, page=1, section="Plant"), Segment(text="Page two text only.", page=2)]
    out = chunker.chunk_segments(segs)
    assert all(len(c.text) <= chunker.MAX_CHARS for c in out)
    p1 = [c for c in out if c.page == 1]
    assert len(p1) >= 3 and all("Page two" not in c.text for c in p1)
    assert [c.text for c in out if c.page == 2] == ["Page two text only."]
    tail = p1[0].text[-200:]
    assert p1[1].text[:400].find(tail[-80:]) >= 0  # about 100 tokens of overlap carried over


def test_table_chunks_repeat_header_and_cover_every_row():
    rows = [["Tag", "Description"]] + [[f"AI-{i:03d}", "x" * 60] for i in range(200)]
    out = chunker.chunk_table(Table(rows=rows, sheet="Points", first_row=1), max_chars=1200)
    assert len(out) > 1 and all(c.text.startswith("| Tag | Description |") for c in out)
    assert out[0].cell_range.startswith("A2:") and out[-1].cell_range.endswith(":B201")
    assert sum(c.text.count("| AI-") for c in out) == 200


# ---------------------------------------------------------------- pipeline and retrieval

def _building(client, name: str) -> str:
    r = client.post(f"{API}/buildings", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _upload(client, bid: str, name: str, data: bytes, ctype: str, kind: str = "functional_description") -> dict:
    r = client.post(f"{API}/buildings/{bid}/documents", data={"kind": kind}, files=[("files", (name, data, ctype))])
    assert r.status_code == 202, r.text
    did = r.json()["documents"][0]["id"]
    return client.get(f"{API}/documents/{did}/status").json()


def test_upload_reads_and_indexes_documents(client):
    bid = _building(client, "Doc pipeline")
    d = _upload(client, bid, "fd.docx", _docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert d["status"] == "extracted" and d["tables"] == 1 and d["chunks"] >= 2
    assert "AI is disabled" in (d["index_warning"] or "")
    wb = _xlsx()  # openpyxl stamps the save time, so the duplicate must reuse these bytes
    x = _upload(client, bid, "points.xlsx", wb, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                kind="bms_export")
    chunks = client.get(f"{API}/documents/{x['id']}/chunks").json()["items"]
    assert chunks[0]["sheet"] == "Points" and chunks[0]["cell_range"] == "B4:D5"
    tables = client.get(f"{API}/documents/{x['id']}/tables").json()
    assert tables[0]["cell_range"] == "B3:D5" and tables[0]["n_rows"] == 3
    again = client.post(f"{API}/buildings/{bid}/documents", data={"kind": "bms_export"},
                        files=[("files", ("copy.xlsx", wb, "application/octet-stream"))]).json()
    assert again["duplicates"] == [x["id"]]


def test_retrieval_never_crosses_buildings(client, db):
    a, b = _building(client, "Tower A"), _building(client, "Tower B")
    _upload(client, a, "a.txt", FD_TEXT.encode(), "text/plain")
    _upload(client, b, "b.txt", FD_TEXT.replace("AHU-1", "AHU-9").encode(), "text/plain")
    for bid in (a, b):
        hits = retrieval.search(db, building_id=uuid.UUID(bid), query="supply air temperature reset AHU")
        assert hits and {str(h.chunk.building_id) for h in hits} == {bid}
    with pytest.raises(TypeError):
        retrieval.search(db, building_id=a, query="supply air")  # type: ignore[arg-type]


def test_not_embedded_is_sql_null_and_embedding_indexes(client, db, fake_ollama):
    bid = _building(client, "Embed tower")
    from app.core.config import get_settings
    get_settings().ai_enabled = False  # read without the background indexer; restored by the fixture
    d = _upload(client, bid, "fd.txt", FD_TEXT.encode(), "text/plain")
    get_settings().ai_enabled = True
    did = uuid.UUID(d["id"])
    unembedded = db.scalar(select(func.count()).select_from(DocumentChunk).where(
        DocumentChunk.document_id == did, DocumentChunk.embedding.is_(None)))
    assert unembedded == d["chunks"] > 0
    assert pipeline.embed_document(db, did) == "indexed"
    db.commit()
    doc = db.get(BuildingDocument, did)
    assert doc.summary["embedded"] == d["chunks"] and "index_warning" not in doc.summary
    hits = retrieval.search(db, building_id=uuid.UUID(bid), query="duct static pressure trim and respond")
    assert hits[0].vector_score is not None and "trim and respond" in hits[0].chunk.text


def test_missing_embedding_model_is_recorded(client, db, fake_ollama):
    bid = _building(client, "No embed tower")
    from app.core.config import get_settings
    get_settings().ai_enabled = False
    d = _upload(client, bid, "fd.txt", FD_TEXT.encode(), "text/plain")
    get_settings().ai_enabled = True
    fake_ollama.models = ["qwen3.5:27b"]
    from app.ai import registry
    registry.clear_cache()
    assert pipeline.embed_document(db, uuid.UUID(d["id"])) == "extracted"
    doc = db.get(BuildingDocument, uuid.UUID(d["id"]))
    assert "Embeddings not generated" in doc.summary["index_warning"] and doc.summary["embedded"] == 0
    hits = retrieval.search(db, building_id=uuid.UUID(bid), query="supply air temperature")
    assert hits and hits[0].vector_score is None  # keyword retrieval still works
