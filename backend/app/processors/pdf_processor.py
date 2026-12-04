"""PDF text per page.

Text is rebuilt the way the original pdf.js reader did: words in content-stream order joined with a space, and a line
break whenever the baseline moves by more than 2 points; only the first 80 pages are read. PyMuPDF is used first and
pdfplumber (the first port's reader) when PyMuPDF is unavailable or fails on a file."""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from ..document_processing.pdf_text import MAX_PAGES, DocumentError

log = logging.getLogger("bvd.pdf")


@dataclass
class PdfText:
    pages: list[str]
    page_count: int
    method: str

    @property
    def text(self) -> str:
        return "".join(self.pages)


def _join(words: list[tuple[float, str]]) -> str:
    out, line, last_y = "", "", None
    for y, w in words:
        if last_y is not None and abs(y - last_y) > 2:
            out += line + "\n"
            line = ""
        line += w + " "
        last_y = y
    return out + line + "\n"


def _pymupdf(data: bytes) -> PdfText:
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass:
            raise DocumentError("The PDF is password protected.")
        pages = []
        for page in doc.pages(0, min(doc.page_count, MAX_PAGES)):
            words = page.get_text("words", sort=False)
            pages.append(_join([(w[3], w[4]) for w in words]))
        return PdfText(pages=pages, page_count=doc.page_count, method="pymupdf")


def _pdfplumber(data: bytes) -> PdfText:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = []
        for page in pdf.pages[:MAX_PAGES]:
            words = page.extract_words(use_text_flow=True, keep_blank_chars=True, x_tolerance=1.5)
            pages.append(_join([(w["bottom"], w["text"]) for w in words]))
        return PdfText(pages=pages, page_count=len(pdf.pages), method="pdfplumber")


def extract(data: bytes) -> PdfText:
    try:
        return _pymupdf(data)
    except DocumentError:
        raise
    except Exception as e:  # noqa: BLE001 - fall back to the second reader on any PyMuPDF failure
        log.warning("pymupdf failed, using pdfplumber", extra={"error": type(e).__name__})
    try:
        return _pdfplumber(data)
    except Exception as e:  # noqa: BLE001
        raise DocumentError(f"Could not read the PDF: {e}") from e
