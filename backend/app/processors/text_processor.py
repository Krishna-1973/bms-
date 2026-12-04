"""Plain text and Markdown: split into (section, paragraph) blocks. Markdown headings (#) and numbered headings such as
'5.16.2 Supply air temperature control' start a section."""
from __future__ import annotations

import re

from ..document_processing.pdf_text import decode_text

MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
NUM_HEADING = re.compile(r"^\s*(\d+(?:\.\d+){0,4})\.?\s+([A-Z][^\n]{2,120})$")


def heading(line: str) -> str | None:
    m = MD_HEADING.match(line)
    if m:
        return m.group(1).strip()[:300]
    m = NUM_HEADING.match(line)
    if m and len(line) <= 130 and not line.rstrip().endswith((".", ",", ";")):
        return line.strip()[:300]
    return None


def blocks(text: str) -> list[tuple[str | None, str]]:
    out: list[tuple[str | None, str]] = []
    section: str | None = None
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append((section, "\n".join(para).strip()))
            para.clear()

    for line in text.splitlines():
        h = heading(line)
        if h:
            flush()
            section = h
            out.append((section, line.strip()))
            continue
        if not line.strip():
            flush()
            continue
        para.append(line.rstrip())
    flush()
    return [(s, t) for s, t in out if t]


def extract(data: bytes) -> tuple[str, list[tuple[str | None, str]]]:
    text = decode_text(data)
    return text, blocks(text)
