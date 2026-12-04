"""Read any accepted document into one shape: text segments (with page, sheet, section) and tables (with page or
sheet and cell origin). PDF pages without a text layer are OCR'd when Tesseract is available; otherwise they are
listed as unreadable, never filled in."""
from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass, field

from ..document_processing.pdf_text import MAX_PAGES, DocumentError, decode_text
from ..processors import docx_processor, ocr, pdf_processor, text_processor
from ..processors.validation import DOCX, PDF, WORKBOOK_EXT, ValidatedUpload

log = logging.getLogger("bvd.extract")
MAX_TABLE_ROWS = 20000


@dataclass
class Segment:
    text: str
    page: int | None = None
    sheet: str | None = None
    cell_range: str | None = None
    section: str | None = None
    source: str = "text"


@dataclass
class Table:
    rows: list[list[str]]
    page: int | None = None
    sheet: str | None = None
    first_row: int = 1  # 1-based worksheet row of rows[0] (worksheets and CSV only)
    first_col: int = 1

    @property
    def n_cols(self) -> int:
        return max((len(r) for r in self.rows), default=0)

    @property
    def cell_range(self) -> str | None:
        if self.page is not None or not self.rows:
            return None
        return f"{col_letter(self.first_col)}{self.first_row}:{col_letter(self.first_col + self.n_cols - 1)}" \
               f"{self.first_row + len(self.rows) - 1}"


@dataclass
class Extracted:
    method: str
    segments: list[Segment] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    pages: list[str] = field(default_factory=list)  # PDF: text per page (OCR text where the page had none)
    page_count: int | None = None
    ocr_pages: list[int] = field(default_factory=list)
    unreadable_pages: list[int] = field(default_factory=list)
    sheets: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    title: str | None = None

    @property
    def text(self) -> str:
        return "\n".join(s.text for s in self.segments)

    @property
    def has_content(self) -> bool:
        return any(s.text.strip() for s in self.segments) or any(t.rows for t in self.tables)


def col_letter(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s or "A"


def _cell(c: object) -> str:
    if c is None:
        return ""
    if isinstance(c, float) and c.is_integer():
        return str(int(c))
    return str(c).strip()


def _first_line(text: str) -> str | None:
    for ln in text.splitlines():
        t = ln.strip()
        if len(t) >= 4:
            return t[:200]
    return None


def _pdf_tables(data: bytes) -> list[Table]:
    import pdfplumber
    out: list[Table] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for i, page in enumerate(pdf.pages[:MAX_PAGES]):
                for t in page.extract_tables() or []:
                    rows = [[_cell(c) for c in r] for r in t if r and any(_cell(c) for c in r)]
                    if len(rows) >= 2:
                        out.append(Table(rows=rows, page=i + 1))
    except Exception:  # noqa: BLE001 - tables are an extra; the text is already read
        log.warning("pdf table extraction failed", exc_info=True)
    return out


def _pdf_title(data: bytes) -> str | None:
    try:
        import pymupdf
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            t = (doc.metadata or {}).get("title") or ""
            return t.strip()[:300] or None
    except Exception:  # noqa: BLE001
        return None


def extract_pdf(data: bytes, with_tables: bool = True) -> Extracted:
    r = pdf_processor.extract(data)
    ex = Extracted(method=r.method, page_count=r.page_count, pages=list(r.pages))
    empty = [i for i, p in enumerate(r.pages) if ocr.needs_ocr(p)]
    if empty:
        got = ocr.ocr_pdf_pages(data, empty)
        for i in empty:
            if got.get(i, "").strip():
                ex.pages[i] = got[i]
                ex.ocr_pages.append(i + 1)
            else:
                ex.unreadable_pages.append(i + 1)
        if ex.unreadable_pages:
            why = "OCR is not available on this server (Tesseract not installed)" if not ocr.available() \
                else "OCR found no text"
            ex.warnings.append(f"{len(ex.unreadable_pages)} page(s) have no text layer and could not be read: {why}. "
                               f"Pages: {', '.join(map(str, ex.unreadable_pages[:30]))}"
                               f"{'…' if len(ex.unreadable_pages) > 30 else ''}.")
    if r.page_count > MAX_PAGES:
        ex.warnings.append(f"Only the first {MAX_PAGES} of {r.page_count} pages were read.")
    section: str | None = None
    for i, text in enumerate(ex.pages):
        src = "ocr" if (i + 1) in ex.ocr_pages else "text"
        for sec, para in text_processor.blocks(text):
            section = sec or section
            ex.segments.append(Segment(text=para, page=i + 1, section=section, source=src))
    if with_tables:
        ex.tables = _pdf_tables(data)
    ex.title = _pdf_title(data) or _first_line(ex.pages[0] if ex.pages else "")
    return ex


def extract_workbook(data: bytes, name: str) -> Extracted:
    from ..document_processing.matrix import _sheets
    sheets = _sheets(data, name)
    ex = Extracted(method="workbook", sheets=list(sheets))
    for sname, rows in sheets.items():
        idx = [i for i, r in enumerate(rows) if r and any(_cell(c) for c in r)]
        if not idx:
            continue
        top, bottom = idx[0], idx[-1]
        cols = [j for r in rows[top:bottom + 1] if r for j, c in enumerate(r) if _cell(c)]
        left, right = min(cols), max(cols)
        block = [[_cell(c) for c in (list(r or []) + [None] * (right + 1))[left:right + 1]] for r in rows[top:bottom + 1]]
        if len(block) > MAX_TABLE_ROWS:
            ex.warnings.append(f"Sheet {sname}: only the first {MAX_TABLE_ROWS} rows were read.")
            block = block[:MAX_TABLE_ROWS]
        ex.tables.append(Table(rows=block, sheet=str(sname)[:120], first_row=top + 1, first_col=left + 1))
    ex.title = name
    return ex


def _delimiter(text: str) -> str:
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    counts = {d: first.count(d) for d in (",", "\t", ";", "|")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] else ","


def _tabular(rows: list[list[str]]) -> bool:
    """At least three rows and most of them with the same number (> 1) of columns."""
    widths = [len(r) for r in rows if any(r)]
    if len(widths) < 3:
        return False
    common = max(set(widths), key=widths.count)
    return common > 1 and widths.count(common) >= 0.7 * len(widths)


def extract_delimited(data: bytes, name: str) -> Extracted:
    text = decode_text(data)
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=_delimiter(text))]
    ex = Extracted(method="csv", title=name)
    if len(rows) > MAX_TABLE_ROWS:
        ex.warnings.append(f"Only the first {MAX_TABLE_ROWS} rows were read.")
        rows = rows[:MAX_TABLE_ROWS]
    if sum(1 for r in rows if len(r) > 1) >= 2:
        ex.tables.append(Table(rows=rows, first_row=1))
    else:
        ex.segments = [Segment(text=t, section=s) for s, t in text_processor.blocks(text)]
    ex.pages = [text]
    return ex


def extract_text(data: bytes, name: str) -> Extracted:
    text, blocks = text_processor.extract(data)
    ex = Extracted(method="text", pages=[text], segments=[Segment(text=t, section=s) for s, t in blocks])
    ex.title = next((s for s, _ in blocks if s), None) or _first_line(text) or name
    return ex


def extract_docx(data: bytes, name: str) -> Extracted:
    d = docx_processor.extract(data)
    ex = Extracted(method="docx", segments=[Segment(text=t, section=s) for s, t in d.blocks],
                   tables=[Table(rows=t, first_row=1) for t in d.tables], pages=[d.text])
    ex.title = d.title or next((s for s, _ in d.blocks if s), None) or name
    return ex


def extract(u: ValidatedUpload, with_tables: bool = True) -> Extracted:
    """Everything readable from one validated upload."""
    if u.content_type == PDF:
        return extract_pdf(u.data, with_tables)
    if u.ext in WORKBOOK_EXT:
        return extract_workbook(u.data, u.safe_filename)
    if u.content_type == DOCX:
        return extract_docx(u.data, u.original_filename)
    if u.ext in (".csv", ".tsv"):
        return extract_delimited(u.data, u.original_filename)
    if u.ext in (".txt", ".md"):
        ex = extract_text(u.data, u.original_filename)
        if u.ext == ".txt":
            tab = extract_delimited(u.data, u.original_filename)
            if tab.tables and _tabular(tab.tables[0].rows):
                ex.tables = tab.tables
        return ex
    raise DocumentError(f"Unsupported document type: {u.ext}")
