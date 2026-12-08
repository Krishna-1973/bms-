"""Building documents of any kind: multi-file upload, processing status, the extracted chunks and tables, and the
explicit actions that turn a stored document into an analysis input or confirm its kind."""
from __future__ import annotations

import uuid
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from ...core.database import on_commit
from ...core.errors import NotFound, ValidationFailed
from ...core.security import require_building_access
from ...models import BuildingDocument, DocumentChunk, DocumentTable
from ...repositories import AuditRepository, BuildingRepository
from ...schemas.common import Page
from ...schemas.documents import (
    ApplyIn,
    ApplyOut,
    ChunkOut,
    DocumentKindIn,
    DocumentKindUpdate,
    DocumentOut,
    DocumentStatusOut,
    DocumentsUploadOut,
    TableOut,
)
from ...services import document_service
from .deps import DB, ActorDep, BuildingDep, read_upload

router = APIRouter(tags=["documents"])
MAX_FILES = 20


def get_document(document_id: Annotated[uuid.UUID, Path(description="Document id")], db: DB, actor: ActorDep) -> BuildingDocument:
    doc = db.get(BuildingDocument, document_id)
    if doc is None:
        raise NotFound("Document not found")
    require_building_access(actor, doc.building_id)
    return doc


DocumentDep = Annotated[BuildingDocument, Depends(get_document)]


def status_out(doc: BuildingDocument) -> DocumentStatusOut:
    s = doc.summary or {}
    return DocumentStatusOut(
        id=doc.id, building_id=doc.building_id, kind=doc.kind, original_filename=doc.original_filename, status=doc.status,
        error=doc.error, title=s.get("title"), page_count=doc.page_count, pages=s.get("pages"), tables=int(s.get("tables") or 0),
        chunks=int(s.get("chunks") or 0), embedded=int(s.get("embedded") or 0), ocr_pages=list(s.get("ocr_pages") or []),
        unreadable_pages=list(s.get("unreadable_pages") or []), warnings=list(s.get("warnings") or []),
        index_warning=s.get("index_warning"), classification=s.get("classification"), applied_as=s.get("applied_as"),
        ai_extraction=s.get("ai_extraction"), trend=s.get("trend"))


@router.post("/buildings/{building_id}/documents", response_model=DocumentsUploadOut, status_code=202,
             summary="Upload one or more building documents",
             description="Stores each file (validated, SHA-256 de-duplicated) and reads it in the background: text per page, "
                         "tables, OCR of scanned pages, classification, chunking and indexing. `kind` applies to all files; "
                         "`kinds` (one per file) overrides it. Kind `auto` is classified by rules (and the local model when "
                         "available). Bills, manuals, matrices and point lists are never applied automatically: a document "
                         "that looks like one is marked requires_review with a suggestion, and `apply` makes it an input.")
async def upload_documents(b: BuildingDep, db: DB, actor: ActorDep, files: list[UploadFile] = File(...),
                           kind: DocumentKindIn = Form("auto"), kinds: list[DocumentKindIn] | None = Form(None)):
    from fastapi.concurrency import run_in_threadpool
    if not files:
        raise ValidationFailed("No file uploaded.")
    if len(files) > MAX_FILES:
        raise ValidationFailed(f"Upload at most {MAX_FILES} files at a time.")
    if kinds and len(kinds) != len(files):
        raise ValidationFailed("Give one kind per file, or a single kind for all files.")
    from ...workers.tasks import dispatch, process_document
    out = DocumentsUploadOut(documents=[])
    for i, f in enumerate(files):
        name, data = await read_upload(f)
        doc, dup = await run_in_threadpool(document_service.store_document, db, b, name, data, kinds[i] if kinds else kind)
        out.documents.append(DocumentOut.model_validate(doc))
        if dup:
            out.duplicates.append(doc.id)
            out.messages.append(f"{doc.original_filename} was already uploaded; the stored copy is kept.")
            continue
        on_commit(db, partial(dispatch, process_document, str(doc.id), actor.id))
    AuditRepository(db).record(actor, "upload", "documents", None, b.id, {
        "documents": [str(d.id) for d in out.documents], "duplicates": [str(d) for d in out.duplicates]})
    return out


@router.get("/documents/{document_id}/status", response_model=DocumentStatusOut, summary="Processing status of a document")
def document_status(doc: DocumentDep):
    return status_out(doc)


@router.post("/documents/{document_id}/reprocess", response_model=DocumentStatusOut,
             summary="Read and index the stored file again")
def reprocess_document(doc: DocumentDep, db: DB, actor: ActorDep):
    b = BuildingRepository(db).get(doc.building_id)
    return status_out(document_service.reprocess(db, b, doc, actor))


@router.put("/documents/{document_id}", response_model=DocumentStatusOut, summary="Confirm or correct a reference document's kind")
def update_document(body: DocumentKindUpdate, doc: DocumentDep, db: DB, actor: ActorDep):
    b = BuildingRepository(db).get(doc.building_id)
    return status_out(document_service.set_kind(db, b, doc, body.kind, actor))


@router.post("/documents/{document_id}/apply", response_model=ApplyOut,
             summary="Apply a stored document as an analysis input (bills, manual, matrix or point list)")
def apply_document(body: ApplyIn, doc: DocumentDep, db: DB, actor: ActorDep):
    b = BuildingRepository(db).get(doc.building_id)
    msgs = document_service.apply_as(db, b, doc, body.kind, actor)
    return ApplyOut(document=DocumentOut.model_validate(doc), messages=msgs)


@router.get("/documents/{document_id}/chunks", response_model=Page[ChunkOut], summary="Retrieval chunks read from a document")
def document_chunks(doc: DocumentDep, db: DB, q: str | None = Query(None, max_length=200), page: int | None = Query(None, ge=1),
                    limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
    where = [DocumentChunk.document_id == doc.id, DocumentChunk.building_id == doc.building_id]
    if q:
        where.append(DocumentChunk.text.ilike(f"%{q}%"))
    if page is not None:
        where.append(DocumentChunk.page == page)
    total = int(db.scalar(select(func.count()).select_from(DocumentChunk).where(*where)) or 0)
    rows = db.scalars(select(DocumentChunk).where(*where).order_by(DocumentChunk.ordinal).limit(limit).offset(offset)).all()
    items = [ChunkOut.model_validate(c).model_copy(update={"embedded": c.embedding is not None}) for c in rows]
    return Page[ChunkOut](items=items, total=total, limit=limit, offset=offset)


@router.get("/documents/{document_id}/tables", response_model=list[TableOut], summary="Tables read from a document")
def document_tables(doc: DocumentDep, db: DB, max_rows: int = Query(200, ge=1, le=5000)):
    rows = db.scalars(select(DocumentTable).where(DocumentTable.document_id == doc.id, DocumentTable.building_id == doc.building_id)
                      .order_by(DocumentTable.ordinal)).all()
    return [TableOut.model_validate(t).model_copy(update={"rows": [[str(c) for c in r] for r in (t.rows or [])[:max_rows]]})
            for t in rows]


@router.get("/buildings/{building_id}/documents/dashboard", summary="Document processing dashboard for a building")
def documents_dashboard(b: BuildingDep, db: DB):
    docs = db.scalars(select(BuildingDocument).where(BuildingDocument.building_id == b.id)
                      .order_by(BuildingDocument.created_at.desc())).all()
    counts: dict[str, int] = {}
    for d in docs:
        counts[d.status] = counts.get(d.status, 0) + 1
    return JSONResponse({"counts": counts, "documents": [status_out(d).model_dump(mode="json") for d in docs]})
