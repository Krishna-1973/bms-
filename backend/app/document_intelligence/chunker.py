"""Split extracted content into retrieval chunks of about 800 tokens with 100 tokens of overlap.

A chunk never crosses a page or worksheet boundary, so every chunk has one exact location. Tables are chunked on
their own, by row blocks that repeat the header row, each block with its cell range (worksheets) or page (PDF)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .extract import Extracted, Segment, Table, col_letter

CHARS_PER_TOKEN = 4
TARGET_TOKENS = 800
OVERLAP_TOKENS = 100
MAX_CHARS = TARGET_TOKENS * CHARS_PER_TOKEN
OVERLAP_CHARS = OVERLAP_TOKENS * CHARS_PER_TOKEN


@dataclass
class ChunkSpec:
    text: str
    page: int | None = None
    sheet: str | None = None
    cell_range: str | None = None
    section: str | None = None
    source: str = "text"

    @property
    def token_estimate(self) -> int:
        return estimate_tokens(self.text)


def estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN + 1


def _split_long(text: str, limit: int) -> list[str]:
    """Split one long paragraph at sentence ends, then at whitespace."""
    if len(text) <= limit:
        return [text]
    parts = re.split(r"(?<=[.;:!?])\s+", text)
    out, cur = [], ""
    for p in parts:
        while len(p) > limit:
            cut = p.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            if cur:
                out.append(cur)
                cur = ""
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if cur and len(cur) + 1 + len(p) > limit:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        out.append(cur)
    return [x for x in out if x]


def _tail(text: str, n: int) -> str:
    if len(text) <= n:
        return text
    t = text[-n:]
    sp = t.find(" ")
    return t[sp + 1:] if 0 <= sp < n // 2 else t


def chunk_segments(segments: list[Segment], max_chars: int = MAX_CHARS, overlap: int = OVERLAP_CHARS) -> list[ChunkSpec]:
    out: list[ChunkSpec] = []
    cur: list[str] = []
    cur_len = 0
    head: Segment | None = None

    def emit() -> None:
        nonlocal cur, cur_len
        if cur and head is not None:
            out.append(ChunkSpec(text="\n".join(cur).strip(), page=head.page, sheet=head.sheet, cell_range=head.cell_range,
                                 section=head.section, source=head.source))
        cur, cur_len = [], 0

    for seg in segments:
        if not seg.text.strip():
            continue
        boundary = head is not None and (seg.page != head.page or seg.sheet != head.sheet or seg.source != head.source)
        if boundary:
            emit()
            head = None
        for piece in _split_long(seg.text.strip(), max_chars):
            if head is None:
                head = seg
            if cur and cur_len + len(piece) + 1 > max_chars:
                prev = "\n".join(cur)
                emit()
                head = seg
                carry = _tail(prev, overlap)
                cur, cur_len = ([carry], len(carry)) if carry and len(carry) + len(piece) + 1 <= max_chars else ([], 0)
            cur.append(piece)
            cur_len += len(piece) + 1
    emit()
    return out


def _render_row(r: list[str]) -> str:
    return "| " + " | ".join(c.replace("\n", " ") for c in r) + " |"


def chunk_table(t: Table, max_chars: int = MAX_CHARS) -> list[ChunkSpec]:
    if not t.rows:
        return []
    header = t.rows[0]
    head_line = _render_row(header)
    out: list[ChunkSpec] = []
    start = 1 if len(t.rows) > 1 else 0
    block: list[str] = []
    block_start = start

    def emit(end: int) -> None:
        if not block:
            return
        text = "\n".join([head_line, *block]) if start else "\n".join(block)
        if t.page is not None:
            loc, sheet = None, None
        else:
            r0, r1 = t.first_row + block_start, t.first_row + end - 1
            loc = f"{col_letter(t.first_col)}{r0}:{col_letter(t.first_col + t.n_cols - 1)}{r1}"
            sheet = t.sheet
        out.append(ChunkSpec(text=text, page=t.page, sheet=sheet, cell_range=loc, section=t.sheet, source="table"))

    size = len(head_line)
    for i in range(start, len(t.rows)):
        line = _render_row(t.rows[i])[:max_chars]
        if block and size + len(line) + 1 > max_chars:
            emit(i)
            block, block_start, size = [], i, len(head_line)
        block.append(line)
        size += len(line) + 1
    emit(len(t.rows))
    return out


def chunk(ex: Extracted) -> list[ChunkSpec]:
    """Text chunks in reading order, then table chunks."""
    out = chunk_segments(ex.segments)
    for t in ex.tables:
        out.extend(chunk_table(t))
    return out
