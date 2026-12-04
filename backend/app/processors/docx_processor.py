"""Word documents (.docx, python-docx): paragraphs in order with the current heading as the section, and each table
as rows of cell text. DOCX has no fixed pages, so locations are given by section and table number."""
from __future__ import annotations

import io
from dataclasses import dataclass, field

from ..document_processing.pdf_text import DocumentError


@dataclass
class DocxContent:
    blocks: list[tuple[str | None, str]] = field(default_factory=list)  # (section heading, paragraph text)
    tables: list[list[list[str]]] = field(default_factory=list)
    title: str | None = None

    @property
    def text(self) -> str:
        return "\n".join(t for _, t in self.blocks)


def extract(data: bytes) -> DocxContent:
    try:
        import docx
        d = docx.Document(io.BytesIO(data))
    except Exception as e:  # noqa: BLE001 - python-docx raises several error types for damaged files
        raise DocumentError(f"Could not read the Word document: {e}") from e
    out = DocxContent(title=(d.core_properties.title or None))
    section: str | None = None
    for p in d.paragraphs:
        t = (p.text or "").strip()
        if not t:
            continue
        style = (p.style.name if p.style is not None else "") or ""
        if style.lower().startswith(("heading", "title")):
            section = t[:300]
            if out.title is None and style.lower().startswith("title"):
                out.title = t[:300]
        out.blocks.append((section, t))
    for tb in d.tables:
        rows = [[(c.text or "").strip() for c in r.cells] for r in tb.rows]
        rows = [r for r in rows if any(r)]
        if rows:
            out.tables.append(rows)
    return out
