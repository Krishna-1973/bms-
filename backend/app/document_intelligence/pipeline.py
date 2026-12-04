"""Store what was read from a document (tables and retrieval chunks with their locations), then embed the chunks.

Status after reading: requires_review when nothing readable was found; partial when some pages could not be read;
extracted otherwise. Embedding (in the background) moves extracted to indexed. Without the embedding model the
document stays extracted and keyword retrieval still works."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..models import BuildingDocument, DocumentChunk, DocumentTable
from ..models.intelligence import EMBEDDING_DIM
from . import chunker, tags, trend
from .classify import Classification
from .extract import Extracted

log = logging.getLogger("bvd.indexing")
MAX_STORED_TABLE_ROWS = 5000
EMBED_BATCH = 16
KIND_FRAMEWORK = {"matrix_airah": ["AIRAH"], "matrix_g36": ["G36"]}


def status_for(ex: Extracted) -> str:
    if not ex.has_content:
        return "requires_review"
    if ex.unreadable_pages:
        return "partial"
    return "extracted"


def store(db: Session, doc: BuildingDocument, ex: Extracted, classification: Classification | None = None,
          project_id: uuid.UUID | None = None) -> int:
    """Replace the document's tables and chunks with this content. Returns the number of chunks."""
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    db.execute(delete(DocumentTable).where(DocumentTable.document_id == doc.id))
    for i, t in enumerate(ex.tables):
        db.add(DocumentTable(building_id=doc.building_id, document_id=doc.id, ordinal=i, page=t.page, sheet=t.sheet,
                             cell_range=t.cell_range, n_rows=len(t.rows), n_cols=t.n_cols,
                             rows=t.rows[:MAX_STORED_TABLE_ROWS]))
    doc_fw = KIND_FRAMEWORK.get(doc.kind) or tags.frameworks(f"{ex.title or ''}\n{doc.original_filename}")
    specs = chunker.chunk(ex)
    for i, c in enumerate(specs):
        fw, eq, refs = tags.tag(c.text, doc_fw)
        db.add(DocumentChunk(building_id=doc.building_id, project_id=project_id, document_id=doc.id, ordinal=i,
                             text=c.text, page=c.page, sheet=c.sheet, cell_range=c.cell_range,
                             section=(c.section or None) and c.section[:300], doc_kind=doc.kind, source=c.source,
                             frameworks=fw, equipment=eq, refs=refs, token_estimate=c.token_estimate))
    summary = dict(doc.summary or {})
    summary.update({
        "text_method": ex.method, "title": ex.title, "pages": len(ex.pages) if ex.method not in ("workbook",) else None,
        "tables": len(ex.tables), "chunks": len(specs), "embedded": 0, "sheets": ex.sheets[:50],
        "ocr_pages": ex.ocr_pages[:200], "unreadable_pages": ex.unreadable_pages[:200], "warnings": ex.warnings[:20],
    })
    if classification is not None:
        summary["classification"] = classification.as_dict()
    if doc.kind == "trend_log" or (classification is not None and classification.kind == "trend_log"):
        summary["trend"] = trend.summarise(ex.tables)
    summary.pop("index_warning", None)
    doc.summary = summary
    if ex.page_count is not None:
        doc.page_count = ex.page_count
    doc.status = status_for(ex)
    db.flush()
    return len(specs)


def has_chunks(db: Session, document_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.document_id == document_id)))


def embedding_text(c: DocumentChunk) -> str:
    return f"{c.section}\n{c.text}" if c.section and not c.text.startswith(c.section) else c.text


def embed_document(db: Session, document_id: uuid.UUID) -> str:
    """Embed the chunks that have no embedding yet. Records why when it cannot."""
    from ..ai import registry
    from ..ai.client import AiUnavailable, OllamaClient
    doc = db.get(BuildingDocument, document_id)
    if doc is None:
        return "missing"
    chunks = list(db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc.id, DocumentChunk.embedding.is_(None))
                             .order_by(DocumentChunk.ordinal)))
    summary = dict(doc.summary or {})
    if not chunks:
        return doc.status
    texts = [embedding_text(c) for c in chunks]
    # Each batch is written and committed before the next model call: SQLite allows one writer, and holding the
    # write lock across embedding calls blocks every upload in the building for minutes.
    db.commit()
    done = 0
    try:
        model = registry.require_embedding()
        client = OllamaClient()
        for i in range(0, len(chunks), EMBED_BATCH):
            batch = chunks[i:i + EMBED_BATCH]
            vecs = client.embed(model, texts[i:i + EMBED_BATCH])
            if any(len(v) != EMBEDDING_DIM for v in vecs):
                raise AiUnavailable(f"{model} returns {len(vecs[0])}-dimension vectors; the index stores {EMBEDDING_DIM}. "
                                    "Use a 1024-dimension embedding model such as bge-m3.")
            for c, v in zip(batch, vecs, strict=True):
                c.embedding, c.embedding_model = v, model
            done += len(batch)
            db.commit()
    except AiUnavailable as e:
        summary["index_warning"] = f"Embeddings not generated: {e}. Keyword retrieval still works."
        summary["embedded"] = int(summary.get("embedded") or 0) + done
        doc.summary = summary
        db.flush()
        return doc.status
    summary["embedded"] = int(summary.get("embedded") or 0) + done
    summary.pop("index_warning", None)
    doc.summary = summary
    if doc.status == "extracted":
        doc.status = "indexed"
    db.flush()
    from ..core.events import emit
    emit("document.indexed", {"document_id": str(doc.id), "filename": doc.original_filename,
                              "status": doc.status, "embedded": summary["embedded"],
                              "chunks": summary.get("chunks", 0)}, building_id=doc.building_id)
    return doc.status


def schedule_embedding(db: Session, doc: BuildingDocument) -> None:
    """After the unit of work commits, embed the document's chunks in the background (when AI is enabled)."""
    if not get_settings().ai_enabled:
        doc.summary = {**(doc.summary or {}), "index_warning": "Embeddings not generated: AI is disabled (AI_ENABLED=false). "
                                                               "Keyword retrieval still works."}
        return
    from ..core.database import on_commit
    from ..workers.tasks import dispatch_background, index_document
    did = str(doc.id)
    on_commit(db, lambda: dispatch_background(index_document, did))
