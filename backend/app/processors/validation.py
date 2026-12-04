"""Upload validation: extension allow-list per document kind, content sniffing by magic bytes, size limit, filename
sanitising and SHA-256 for duplicate detection. A file whose bytes do not match its extension is refused."""
from __future__ import annotations

import hashlib
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath

from ..core.config import get_settings
from ..core.errors import PayloadTooLarge, UnsupportedMedia, ValidationFailed

PDF, XLSX, XLS, TEXT = "application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", \
    "application/vnd.ms-excel", "text/plain"
XLSM = "application/vnd.ms-excel.sheet.macroEnabled.12"
CSV = "text/csv"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

EXT_MIME = {".pdf": PDF, ".xlsx": XLSX, ".xlsm": XLSM, ".xls": XLS, ".csv": CSV, ".txt": TEXT, ".tsv": TEXT, ".md": TEXT,
            ".docx": DOCX}

ANY = (".pdf", ".docx", ".txt", ".md", ".csv", ".tsv", ".xlsx", ".xlsm", ".xls")
ALLOWED: dict[str, tuple[str, ...]] = {
    "electricity_bill": (".pdf", ".csv", ".txt", ".tsv"),
    "gas_bill": (".pdf", ".csv", ".txt", ".tsv"),
    "water_bill": (".pdf", ".csv", ".txt", ".tsv"),
    "manual": (".pdf", ".txt", ".md", ".docx"),
    "matrix_airah": (".xlsx", ".xlsm", ".xls"),
    "matrix_g36": (".xlsx", ".xlsm", ".xls"),
    "pointlist": (".csv", ".txt", ".tsv", ".xlsx", ".xlsm"),
    "functional_description": (".pdf", ".docx", ".txt", ".md"),
    "reference_standard": ANY,
    "energy_audit": ANY,
    "equipment_schedule": ANY,
    "bms_export": (".csv", ".txt", ".tsv", ".xlsx", ".xlsm", ".xls"),
    "trend_log": (".csv", ".txt", ".tsv", ".xlsx", ".xlsm", ".xls"),
    "other": ANY,
}
WORKBOOK_EXT = (".xlsx", ".xlsm", ".xls")


@dataclass(frozen=True)
class ValidatedUpload:
    original_filename: str
    safe_filename: str
    ext: str
    content_type: str
    data: bytes
    sha256: str

    @property
    def size(self) -> int:
        return len(self.data)


def safe_filename(name: str) -> str:
    """Basename only, ASCII, no control or path characters, at most 120 characters, extension kept."""
    base = PurePath((name or "").replace("\\", "/")).name
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" .")
    base = re.sub(r"[\s_]+", "_", base)
    if not base or base.startswith("."):
        base = "upload" + base
    stem, dot, ext = base.rpartition(".")
    if dot and len(ext) <= 5:
        return stem[:110] + "." + ext.lower()
    return base[:120]


def _is_text(data: bytes) -> bool:
    head = data[:8192]
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
        return True
    except UnicodeDecodeError as e:
        if e.start >= len(head) - 4:  # cut through a multi-byte character at the sample boundary
            return True
    try:
        head.decode("cp1252")
        return True
    except UnicodeDecodeError:
        return False


def sniff(data: bytes) -> str | None:
    """Content type from the bytes themselves."""
    if data[:5] == b"%PDF-":
        return PDF
    if data[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(BytesIO(data)) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile:
            return None
        if "xl/workbook.xml" in names:
            return XLSM if "xl/vbaProject.bin" in names else XLSX
        if "word/document.xml" in names:
            return DOCX
        return "application/zip"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return XLS
    if _is_text(data):
        return TEXT
    return None


def validate(kind: str, filename: str, data: bytes, max_bytes: int | None = None) -> ValidatedUpload:
    allowed = ALLOWED.get(kind)
    if allowed is None:
        raise ValidationFailed(f"Unknown document kind: {kind}")
    limit = max_bytes or get_settings().max_upload_bytes
    if len(data) > limit:
        raise PayloadTooLarge(f"{filename or 'File'} is larger than the {limit // (1024 * 1024)} MB limit.")
    if not data:
        raise ValidationFailed(f"{filename or 'File'} is empty.")
    safe = safe_filename(filename)
    ext = PurePath(safe).suffix.lower()
    if ext not in allowed:
        raise UnsupportedMedia(f"{safe}: {ext or 'no extension'} is not accepted here. Use {', '.join(allowed)}.")
    found = sniff(data)
    expected = EXT_MIME[ext]
    ok = (found == expected
          or (expected in (CSV, TEXT) and found == TEXT)
          or (expected == XLSX and found == XLSM and ext == ".xlsx"))
    if not ok:
        raise UnsupportedMedia(f"{safe}: the content does not match a {ext} file.")
    return ValidatedUpload(original_filename=(filename or safe)[:300], safe_filename=safe, ext=ext,
                           content_type=found if found != TEXT else expected, data=data,
                           sha256=hashlib.sha256(data).hexdigest())
