"""OCR for scanned PDF pages: PyMuPDF renders the page at 300 dpi and Tesseract reads it.

Only pages with (almost) no text layer are OCR'd. When the Tesseract binary is not installed the caller is told so and
the document is marked partial; OCR text is never invented."""
from __future__ import annotations

import io
import logging
import shutil
from functools import lru_cache
from pathlib import Path

from ..core.config import get_settings

log = logging.getLogger("bvd.ocr")
MIN_TEXT_CHARS = 30
WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")


@lru_cache
def tesseract_cmd() -> str | None:
    s = get_settings()
    if s.tesseract_cmd:
        return s.tesseract_cmd if Path(s.tesseract_cmd).is_file() or shutil.which(s.tesseract_cmd) else None
    found = shutil.which("tesseract")
    if found:
        return found
    return str(WINDOWS_DEFAULT) if WINDOWS_DEFAULT.is_file() else None


def available() -> bool:
    if not get_settings().ocr_enabled:
        return False
    cmd = tesseract_cmd()
    if not cmd:
        return False
    try:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = cmd
        pytesseract.get_tesseract_version()
        return True
    except Exception:  # noqa: BLE001 - any failure means OCR is unavailable
        return False


def needs_ocr(text: str) -> bool:
    return len("".join(text.split())) < MIN_TEXT_CHARS


def ocr_pdf_pages(data: bytes, page_indexes: list[int]) -> dict[int, str]:
    """Text for the given 0-based page indexes. Pages that fail are left out (the caller records a warning)."""
    if not page_indexes or not available():
        return {}
    import pymupdf
    import pytesseract
    from PIL import Image
    s = get_settings()
    out: dict[int, str] = {}
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for i in page_indexes[: s.ocr_max_pages]:
            try:
                pix = doc[i].get_pixmap(dpi=300)
                img = Image.open(io.BytesIO(pix.tobytes("png")))
                out[i] = pytesseract.image_to_string(img, lang=s.ocr_language)
            except Exception:  # noqa: BLE001 - one bad page must not stop the rest
                log.warning("ocr failed on page", extra={"page": i + 1}, exc_info=True)
    return out
