"""Document intelligence: tables and retrieval chunks read from uploaded documents, and the AI task log.

Every row carries building_id; retrieval is always filtered by it, so one building's evidence never reaches another."""
from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON, TypeDecorator

from .base import Base, JSONType, Timestamped, UUIDPk, in_list

EMBEDDING_DIM = 1024
AI_OUTCOMES = ("ok", "invalid", "rejected", "error", "unavailable")


class Embedding(TypeDecorator):
    """pgvector vector(1024) on PostgreSQL; a JSON list of floats elsewhere (SQLite local fallback)."""

    impl = JSON(none_as_null=True)
    cache_ok = True

    def load_dialect_impl(self, dialect):  # type: ignore[no-untyped-def]
        if dialect.name == "postgresql":
            from pgvector.sqlalchemy import Vector
            return dialect.type_descriptor(Vector(EMBEDDING_DIM))
        # none_as_null: "not embedded yet" must be SQL NULL, or `embedding IS NULL` never matches on SQLite
        return dialect.type_descriptor(JSON(none_as_null=True))

    def process_bind_param(self, value, dialect):  # type: ignore[no-untyped-def]
        if value is None:
            return None
        return [float(x) for x in value]

    def process_result_value(self, value, dialect):  # type: ignore[no-untyped-def]
        if value is None:
            return None
        return [float(x) for x in value]


class DocumentTable(UUIDPk, Timestamped, Base):
    """A table read from a document: a pdfplumber table on a page, a worksheet block, a CSV or a DOCX table."""
    __tablename__ = "document_tables"
    __table_args__ = (Index("ix_document_tables_document", "document_id", "ordinal"),)

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="CASCADE"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    sheet: Mapped[str | None] = mapped_column(String(120))
    cell_range: Mapped[str | None] = mapped_column(String(40))
    n_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    n_cols: Mapped[int] = mapped_column(Integer, nullable=False)
    rows: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)


class DocumentChunk(UUIDPk, Timestamped, Base):
    """A retrieval unit with its location in the source (page, sheet, cell range, section)."""
    __tablename__ = "document_chunks"
    __table_args__ = (Index("ix_document_chunks_document", "document_id", "ordinal"),
                      Index("ix_document_chunks_building_kind", "building_id", "doc_kind"))

    building_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"), index=True, nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="SET NULL"))
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="CASCADE"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    sheet: Mapped[str | None] = mapped_column(String(120))
    cell_range: Mapped[str | None] = mapped_column(String(40))
    section: Mapped[str | None] = mapped_column(String(300))
    doc_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    source: Mapped[str] = mapped_column(String(10), default="text", nullable=False)
    frameworks: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    equipment: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    refs: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    token_estimate: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Embedding())
    embedding_model: Mapped[str | None] = mapped_column(String(120))


class AiTask(UUIDPk, Timestamped, Base):
    """One call (with its retries) to the local model: what was asked, of which model, and how it ended."""
    __tablename__ = "ai_tasks"
    __table_args__ = (CheckConstraint(in_list("outcome", AI_OUTCOMES), name="outcome"),
                      Index("ix_ai_tasks_building_created", "building_id", "created_at"))

    building_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("buildings.id", ondelete="CASCADE"))
    run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    document_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("building_documents.id", ondelete="CASCADE"))
    task: Mapped[str] = mapped_column(String(40), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str | None] = mapped_column(String(120))
    outcome: Mapped[str] = mapped_column(String(12), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[float | None] = mapped_column(Float)
    error: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
