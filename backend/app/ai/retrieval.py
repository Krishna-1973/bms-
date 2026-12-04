"""Evidence retrieval for one building. building_id is a required keyword argument with no default and is always the
first filter, so a query can never reach another building's documents.

Ranking: cosine similarity of bge-m3 embeddings (pgvector on PostgreSQL, numpy on SQLite) blended with a keyword score;
keyword only when the embedding model is unavailable or the chunks have no embeddings yet."""
from __future__ import annotations

import logging
import math
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..models import BuildingDocument, DocumentChunk

log = logging.getLogger("bvd.retrieval")
MAX_CANDIDATES = 20000
VECTOR_PREFETCH = 300
STOP = set("a an and are as at be by for from has have in is it its of on or that the this to was were will with what which "
           "how does do any all into not no than then there their these those shall should can may".split())


@dataclass
class Hit:
    chunk: DocumentChunk
    score: float
    document_name: str
    vector_score: float | None = None
    keyword_score: float = 0.0

    @property
    def tokens(self) -> int:
        return self.chunk.token_estimate

    def location(self) -> str:
        c = self.chunk
        parts = [self.document_name]
        if c.page:
            parts.append(f"p.{c.page}")
        if c.sheet:
            parts.append(f"{c.sheet}!{c.cell_range}" if c.cell_range else c.sheet)
        if c.section:
            parts.append(c.section[:80])
        return " · ".join(parts)


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9][a-z0-9.\-]*[a-z0-9]|[a-z0-9]", text.lower()) if t not in STOP and len(t) > 1]


def _keyword_scores(query: str, texts: list[str]) -> list[float]:
    q = list(dict.fromkeys(tokens(query)))
    if not q or not texts:
        return [0.0] * len(texts)
    toks = [tokens(t) for t in texts]
    n = len(texts)
    df = {w: sum(1 for tk in toks if w in tk) for w in q}
    raw = []
    for tk in toks:
        counts: dict[str, int] = {}
        for w in tk:
            counts[w] = counts.get(w, 0) + 1
        length = max(len(tk), 1)
        s = sum(min(counts.get(w, 0), 3) * math.log(1 + n / (1 + df[w])) for w in q)
        raw.append(s / (1 + 0.002 * length))
    top = max(raw) or 1.0
    return [r / top for r in raw]


def _query_embedding(query: str) -> list[float] | None:
    from . import registry
    from .client import AiUnavailable, OllamaClient
    try:
        model = registry.require_embedding()
        return OllamaClient().embed(model, [query])[0]
    except AiUnavailable:
        return None


def _cos(a: Sequence[float], b: Sequence[float]) -> float:
    import numpy as np
    va, vb = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    d = float(np.linalg.norm(va) * np.linalg.norm(vb))
    return float(va @ vb / d) if d else 0.0


def search(db: Session, *, building_id: uuid.UUID, query: str, project_id: uuid.UUID | None = None,
           frameworks: Sequence[str] | None = None, kinds: Sequence[str] | None = None,
           exclude_kinds: Sequence[str] | None = None, document_ids: Sequence[uuid.UUID] | None = None,
           pages: Sequence[int] | None = None, equipment: Sequence[str] | None = None, refs: Sequence[str] | None = None,
           k: int | None = None, use_vectors: bool = True) -> list[Hit]:
    """Top-k chunks of this building for the query, filtered by the metadata given.

    frameworks keeps chunks tagged with one of them or with no framework tag (general documents); equipment and refs keep
    chunks tagged with one of the values, ranked first, and fall back to all chunks when none are tagged."""
    if not isinstance(building_id, uuid.UUID):
        raise TypeError("building_id must be a UUID")
    k = k or get_settings().retrieval_top_k
    q = select(DocumentChunk).where(DocumentChunk.building_id == building_id)
    if project_id is not None:
        q = q.where((DocumentChunk.project_id == project_id) | DocumentChunk.project_id.is_(None))
    if kinds:
        q = q.where(DocumentChunk.doc_kind.in_(list(kinds)))
    if exclude_kinds:
        q = q.where(DocumentChunk.doc_kind.not_in(list(exclude_kinds)))
    if document_ids:
        q = q.where(DocumentChunk.document_id.in_(list(document_ids)))
    if pages:
        q = q.where(DocumentChunk.page.in_(list(pages)))
    qvec = _query_embedding(query) if use_vectors else None
    pg = db.get_bind().dialect.name == "postgresql"
    if qvec is not None and pg:
        q = q.where(DocumentChunk.embedding.is_not(None)).order_by(DocumentChunk.embedding.cosine_distance(qvec))  # type: ignore[union-attr]
        rows = list(db.scalars(q.limit(VECTOR_PREFETCH)))
        unembedded = list(db.scalars(select(DocumentChunk).where(DocumentChunk.building_id == building_id,
                                                                 DocumentChunk.embedding.is_(None)).limit(MAX_CANDIDATES)))
        rows += [c for c in unembedded if _passes_sql_filters(c, project_id, kinds, exclude_kinds, document_ids, pages)]
    else:
        rows = list(db.scalars(q.order_by(DocumentChunk.document_id, DocumentChunk.ordinal).limit(MAX_CANDIDATES)))
    if frameworks:
        fw = set(frameworks)
        rows = [c for c in rows if not c.frameworks or fw & set(c.frameworks)]
    if not rows:
        return []
    kw = _keyword_scores(query, [f"{c.section or ''} {c.text}" for c in rows])
    want_eq = {e.upper() for e in equipment or []}
    want_ref = set(refs or [])
    names = {d.id: d.original_filename for d in db.scalars(select(BuildingDocument).where(
        BuildingDocument.building_id == building_id, BuildingDocument.id.in_({c.document_id for c in rows})))}
    hits: list[Hit] = []
    for c, ks in zip(rows, kw, strict=True):
        vs = _cos(qvec, c.embedding) if qvec is not None and c.embedding is not None else None
        score = 0.65 * max(vs, 0.0) + 0.35 * ks if vs is not None else ks
        if want_eq and want_eq & {e.upper() for e in c.equipment or []}:
            score += 0.15
        if want_ref and want_ref & set(c.refs or []):
            score += 0.2
        if score <= 0:
            continue
        hits.append(Hit(chunk=c, score=round(score, 4), document_name=names.get(c.document_id, "document"),
                        vector_score=None if vs is None else round(vs, 4), keyword_score=round(ks, 4)))
    hits.sort(key=lambda h: (-h.score, str(h.chunk.document_id), h.chunk.ordinal))
    return hits[:k]


def _passes_sql_filters(c: DocumentChunk, project_id, kinds, exclude_kinds, document_ids, pages) -> bool:  # type: ignore[no-untyped-def]
    return ((project_id is None or c.project_id in (None, project_id)) and (not kinds or c.doc_kind in kinds)
            and (not exclude_kinds or c.doc_kind not in exclude_kinds) and (not document_ids or c.document_id in document_ids)
            and (not pages or c.page in pages))


def budget(hits: list[Hit], max_tokens: int | None = None) -> list[Hit]:
    """Keep the best hits that fit in the evidence budget (about half the model context)."""
    limit = max_tokens or get_settings().ollama_num_ctx // 2
    out, used = [], 0
    for h in hits:
        if used + h.tokens > limit:
            continue
        out.append(h)
        used += h.tokens
    return out


def format_evidence(hits: list[Hit], max_chars: int = 2400) -> str:
    if not hits:
        return "(no excerpts found in this building's documents)"
    blocks = []
    for h in hits:
        text = h.chunk.text if len(h.chunk.text) <= max_chars else h.chunk.text[:max_chars] + " …"
        blocks.append(f"[chunk_id={h.chunk.id}] {h.location()}\n{text}")
    return "\n\n".join(blocks)
