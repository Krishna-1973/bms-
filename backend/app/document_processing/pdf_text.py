"""Text extraction for uploaded documents.

PDF text is rebuilt the way the original pdf.js reader did it: text runs in content-stream order, joined with a
space, with a line break whenever the baseline moves by more than 2 points. Only the first 80 pages are read.
"""
from __future__ import annotations

import io
import re

MAX_PAGES = 80


class DocumentError(ValueError):
    pass


def is_pdf(name: str) -> bool:
    return bool(re.search(r"\.pdf$", name or "", re.I))


def decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def pdf_pages(data: bytes) -> list[str]:
    try:
        import pdfplumber
    except ImportError as e:  # pragma: no cover - dependency is in requirements.txt
        raise DocumentError("PDF reader is not installed on the server. Paste the text instead.") from e
    pages: list[str] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages[:MAX_PAGES]:
                words = page.extract_words(use_text_flow=True, keep_blank_chars=True, x_tolerance=1.5)
                out, line, last_y = "", "", None
                for w in words:
                    y = w["bottom"]
                    if last_y is not None and abs(y - last_y) > 2:
                        out += line + "\n"
                        line = ""
                    line += w["text"] + " "
                    last_y = y
                pages.append(out + line + "\n")
    except Exception as e:
        raise DocumentError(f"Could not read the PDF: {e}") from e
    return pages


def read_upload(name: str, data: bytes) -> dict:
    """Returns {"name", "pdf", "text", "pages"} — the shape the bill and manual parsers take."""
    if is_pdf(name):
        pages = pdf_pages(data)
        return {"name": name, "pdf": True, "text": "".join(pages), "pages": pages}
    text = decode_text(data)
    return {"name": name, "pdf": False, "text": text, "pages": [text]}
