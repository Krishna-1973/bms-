"""Citation checks: a quote must come from a chunk that was actually retrieved for this request, and must appear in that
chunk's text. Location (document, page, sheet, cell range) is always taken from the stored chunk, never from the model."""
from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass

from ..engines.core.features import is_reference_line
from .retrieval import Hit

MIN_QUOTE = 8
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                         "\u00a0": " ", "\u2212": "-", "\u00b2": "2", "\u00b3": "3"})


def normalise(s: str) -> str:
    s = (s or "").translate(_QUOTES).lower()
    s = re.sub(r"[|*_`#>]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" .,;:")


@dataclass
class ResolvedCitation:
    chunk_id: str
    document_id: str
    document_name: str
    page: int | None
    sheet: str | None
    cell_range: str | None
    section: str | None
    quote: str

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def location(self) -> str:
        parts = []
        if self.page:
            parts.append(f"p.{self.page}")
        if self.sheet:
            parts.append(f"{self.sheet}!{self.cell_range}" if self.cell_range else self.sheet)
        if self.section and not self.page and not self.sheet:
            parts.append(self.section[:60])
        return ", ".join(parts)


def quote_in(quote: str, text: str) -> bool:
    """The quote (or each part of it, split at an ellipsis) appears in the text, in order."""
    nt = normalise(text)
    parts = [normalise(x) for x in re.split(r"\.\.\.|\u2026", quote)]
    parts = [x for x in parts if x]
    if not parts or sum(len(x) for x in parts) < MIN_QUOTE:
        return False
    pos = 0
    for x in parts:
        i = nt.find(x, pos)
        if i < 0:
            return False
        pos = i + len(x)
    return True


def resolve(citations: list, hits: dict[str, Hit]) -> tuple[list[ResolvedCitation], list[str]]:
    """Check each citation against the retrieved chunks. Returns the resolved citations and the errors."""
    out: list[ResolvedCitation] = []
    errors: list[str] = []
    for i, c in enumerate(citations):
        h = hits.get(str(c.chunk_id).strip())
        if h is None:
            errors.append(f"citation {i + 1}: chunk_id {c.chunk_id} is not one of the excerpts given")
            continue
        if not quote_in(c.quote, h.chunk.text):
            errors.append(f"citation {i + 1}: the quote is not in excerpt {c.chunk_id} (copy the words exactly)")
            continue
        if is_reference_line(c.quote, labels=False):
            errors.append(f"citation {i + 1}: the quote is a legend, naming-table or product line, not a clause (cite the "
                          "sentence that says how it is controlled, or say it was not found)")
            continue
        ch = h.chunk
        out.append(ResolvedCitation(chunk_id=str(ch.id), document_id=str(ch.document_id), document_name=h.document_name,
                                    page=ch.page, sheet=ch.sheet, cell_range=ch.cell_range, section=ch.section,
                                    quote=c.quote.strip()[:600]))
    return out, errors


def hit_map(hits: list[Hit]) -> dict[str, Hit]:
    return {str(h.chunk.id): h for h in hits}


def is_uuid(s: str) -> bool:
    try:
        uuid.UUID(s)
        return True
    except ValueError:
        return False
