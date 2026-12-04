"""Embeddings and findings: the chunk embedding (pgvector vector(1024) with an HNSW cosine index on PostgreSQL, JSON on
SQLite), requirement sets from reference workbooks, AI findings with their cited evidence, report evidence, report
validation / approval / data version, the overview report kind, the AI status of runs and the gap category.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0004'
down_revision: Union[str, None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
TS = sa.DateTime(timezone=True)
EMPTY_LIST, EMPTY_OBJ = sa.text("'[]'"), sa.text("'{}'")


def _pg() -> bool:
    return op.get_context().dialect.name == "postgresql"


def upgrade() -> None:
    if _pg():
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
        from pgvector.sqlalchemy import Vector
        emb_type: sa.types.TypeEngine = Vector(1024)
    else:
        emb_type = sa.JSON()
    with op.batch_alter_table('document_chunks', schema=None) as batch_op:
        batch_op.add_column(sa.Column('embedding', emb_type, nullable=True))
    if _pg():
        op.execute("CREATE INDEX ix_document_chunks_embedding_hnsw ON document_chunks USING hnsw (embedding vector_cosine_ops)")

    op.create_table('requirement_sets',
    sa.Column('building_id', sa.Uuid(), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('document_id', sa.Uuid(), nullable=True),
    sa.Column('framework', sa.String(length=8), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=300), nullable=False),
    sa.Column('sheet', sa.String(length=120), nullable=True),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('n_items', sa.Integer(), nullable=False),
    sa.Column('items', JSON, nullable=False),
    sa.Column('actor', sa.String(length=120), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TS, nullable=False),
    sa.Column('updated_at', TS, nullable=False),
    sa.CheckConstraint("framework IN ('AIRAH', 'G36')", name=op.f('ck_requirement_sets_framework')),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_requirement_sets_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['document_id'], ['building_documents.id'], name=op.f('fk_requirement_sets_document_id_building_documents'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_requirement_sets_project_id_projects'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_requirement_sets')),
    sa.UniqueConstraint('project_id', 'framework', 'version', name=op.f('uq_requirement_sets_project_id_framework_version'))
    )
    with op.batch_alter_table('requirement_sets', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_requirement_sets_building_id'), ['building_id'], unique=False)

    op.create_table('ai_findings',
    sa.Column('run_id', sa.Uuid(), nullable=False),
    sa.Column('building_id', sa.Uuid(), nullable=False),
    sa.Column('ai_task_id', sa.Uuid(), nullable=True),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('finding_id', sa.String(length=40), nullable=False),
    sa.Column('framework', sa.String(length=8), nullable=False),
    sa.Column('scope', sa.String(length=40), nullable=False),
    sa.Column('requirement_reference', sa.String(length=120), nullable=False),
    sa.Column('equipment', sa.String(length=200), nullable=True),
    sa.Column('finding_title', sa.String(length=200), nullable=False),
    sa.Column('expected_condition', sa.Text(), nullable=False),
    sa.Column('actual_condition', sa.Text(), nullable=False),
    sa.Column('gap_description', sa.Text(), nullable=False),
    sa.Column('ai_severity', sa.String(length=14), nullable=False),
    sa.Column('rule_severity', sa.String(length=14), nullable=False),
    sa.Column('rule', sa.String(length=80), nullable=False),
    sa.Column('priority', sa.String(length=14), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=False),
    sa.Column('verification_status', sa.String(length=20), nullable=False),
    sa.Column('recommended_action', sa.Text(), nullable=False),
    sa.Column('verification_method', sa.Text(), nullable=False),
    sa.Column('points_referenced', JSON, nullable=False),
    sa.Column('validation_status', sa.String(length=12), nullable=False),
    sa.Column('validation_notes', JSON, nullable=False),
    sa.Column('model', sa.String(length=120), nullable=True),
    sa.Column('prompt_version', sa.String(length=20), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TS, nullable=False),
    sa.Column('updated_at', TS, nullable=False),
    sa.CheckConstraint("framework IN ('AIRAH', 'G36')", name=op.f('ck_ai_findings_framework')),
    sa.CheckConstraint("rule_severity IN ('Critical', 'High', 'Medium', 'Low', 'Informational')", name=op.f('ck_ai_findings_rule_severity')),
    sa.CheckConstraint("validation_status IN ('accepted', 'downgraded', 'rejected')", name=op.f('ck_ai_findings_validation_status')),
    sa.CheckConstraint("verification_status IN ('VERIFIED', 'MAPPED_UNVERIFIED', 'INFERRED', 'MISSING', 'CONFLICTING', 'NOT_APPLICABLE')", name=op.f('ck_ai_findings_verification_status')),
    sa.CheckConstraint('confidence >= 0 AND confidence <= 1', name=op.f('ck_ai_findings_confidence')),
    sa.ForeignKeyConstraint(['ai_task_id'], ['ai_tasks.id'], name=op.f('fk_ai_findings_ai_task_id_ai_tasks'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_ai_findings_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['run_id'], ['analysis_runs.id'], name=op.f('fk_ai_findings_run_id_analysis_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ai_findings'))
    )
    with op.batch_alter_table('ai_findings', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ai_findings_building_id'), ['building_id'], unique=False)
        batch_op.create_index('ix_ai_findings_run_seq', ['run_id', 'seq'], unique=False)

    op.create_table('report_evidence',
    sa.Column('report_id', sa.Uuid(), nullable=False),
    sa.Column('building_id', sa.Uuid(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('document_id', sa.Uuid(), nullable=True),
    sa.Column('chunk_id', sa.Uuid(), nullable=True),
    sa.Column('document_name', sa.String(length=300), nullable=False),
    sa.Column('document_sha256', sa.String(length=64), nullable=True),
    sa.Column('page', sa.Integer(), nullable=True),
    sa.Column('sheet', sa.String(length=120), nullable=True),
    sa.Column('cell_range', sa.String(length=40), nullable=True),
    sa.Column('label', sa.Text(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_report_evidence_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['chunk_id'], ['document_chunks.id'], name=op.f('fk_report_evidence_chunk_id_document_chunks'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['document_id'], ['building_documents.id'], name=op.f('fk_report_evidence_document_id_building_documents'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['report_id'], ['generated_reports.id'], name=op.f('fk_report_evidence_report_id_generated_reports'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_report_evidence'))
    )
    with op.batch_alter_table('report_evidence', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_report_evidence_building_id'), ['building_id'], unique=False)
        batch_op.create_index('ix_report_evidence_report', ['report_id', 'ordinal'], unique=False)

    op.create_table('finding_evidence',
    sa.Column('finding_id', sa.Uuid(), nullable=False),
    sa.Column('building_id', sa.Uuid(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('chunk_id', sa.Uuid(), nullable=True),
    sa.Column('document_id', sa.Uuid(), nullable=True),
    sa.Column('document_name', sa.String(length=300), nullable=False),
    sa.Column('page', sa.Integer(), nullable=True),
    sa.Column('sheet', sa.String(length=120), nullable=True),
    sa.Column('cell_range', sa.String(length=40), nullable=True),
    sa.Column('section', sa.String(length=300), nullable=True),
    sa.Column('quote', sa.Text(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_finding_evidence_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['chunk_id'], ['document_chunks.id'], name=op.f('fk_finding_evidence_chunk_id_document_chunks'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['document_id'], ['building_documents.id'], name=op.f('fk_finding_evidence_document_id_building_documents'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['finding_id'], ['ai_findings.id'], name=op.f('fk_finding_evidence_finding_id_ai_findings'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_finding_evidence'))
    )
    with op.batch_alter_table('finding_evidence', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_finding_evidence_finding_id'), ['finding_id'], unique=False)

    with op.batch_alter_table('analysis_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('evidence', JSON, nullable=False, server_default=EMPTY_OBJ))
        batch_op.add_column(sa.Column('ai_status', sa.String(length=12), nullable=False, server_default='pending'))
        batch_op.add_column(sa.Column('ai_summary', JSON, nullable=False, server_default=EMPTY_OBJ))
        batch_op.create_check_constraint(op.f('ck_analysis_runs_ai_status'),
                                         sa.text("ai_status IN ('pending', 'running', 'done', 'partial', 'unavailable', 'failed')"))

    with op.batch_alter_table('generated_reports', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_generated_reports_framework'), type_='check')
        batch_op.drop_constraint(op.f('ck_generated_reports_kind'), type_='check')
        batch_op.add_column(sa.Column('run_ids', JSON, nullable=False, server_default=EMPTY_LIST))
        batch_op.add_column(sa.Column('data_version', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('validation_status', sa.String(length=10), nullable=False, server_default='pending'))
        batch_op.add_column(sa.Column('validation', JSON, nullable=False, server_default=EMPTY_OBJ))
        batch_op.add_column(sa.Column('approved_by', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('approved_at', TS, nullable=True))
        batch_op.add_column(sa.Column('narratives', JSON, nullable=False, server_default=EMPTY_OBJ))
        batch_op.create_check_constraint(op.f('ck_generated_reports_framework'), sa.text("framework IN ('AIRAH', 'G36', 'BOTH')"))
        batch_op.create_check_constraint(op.f('ck_generated_reports_kind'), sa.text("kind IN ('executive', 'detailed_gap', 'overview')"))
        batch_op.create_check_constraint(op.f('ck_generated_reports_validation_status'),
                                         sa.text("validation_status IN ('pending', 'passed', 'warnings', 'failed')"))

    with op.batch_alter_table('identified_gaps', schema=None) as batch_op:
        batch_op.add_column(sa.Column('category', sa.String(length=14), nullable=True))
        batch_op.add_column(sa.Column('category_rule', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('evidence_status', sa.String(length=20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('identified_gaps', schema=None) as batch_op:
        batch_op.drop_column('evidence_status')
        batch_op.drop_column('category_rule')
        batch_op.drop_column('category')

    op.execute("DELETE FROM generated_reports WHERE kind = 'overview' OR framework = 'BOTH'")
    with op.batch_alter_table('generated_reports', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_generated_reports_validation_status'), type_='check')
        batch_op.drop_constraint(op.f('ck_generated_reports_kind'), type_='check')
        batch_op.drop_constraint(op.f('ck_generated_reports_framework'), type_='check')
        batch_op.drop_column('narratives')
        batch_op.drop_column('approved_at')
        batch_op.drop_column('approved_by')
        batch_op.drop_column('validation')
        batch_op.drop_column('validation_status')
        batch_op.drop_column('data_version')
        batch_op.drop_column('run_ids')
        batch_op.create_check_constraint(op.f('ck_generated_reports_framework'), sa.text("framework IN ('AIRAH', 'G36')"))
        batch_op.create_check_constraint(op.f('ck_generated_reports_kind'), sa.text("kind IN ('executive', 'detailed_gap')"))

    with op.batch_alter_table('analysis_runs', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_analysis_runs_ai_status'), type_='check')
        batch_op.drop_column('ai_summary')
        batch_op.drop_column('ai_status')
        batch_op.drop_column('evidence')

    with op.batch_alter_table('finding_evidence', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_finding_evidence_finding_id'))
    op.drop_table('finding_evidence')
    with op.batch_alter_table('report_evidence', schema=None) as batch_op:
        batch_op.drop_index('ix_report_evidence_report')
        batch_op.drop_index(batch_op.f('ix_report_evidence_building_id'))
    op.drop_table('report_evidence')
    with op.batch_alter_table('ai_findings', schema=None) as batch_op:
        batch_op.drop_index('ix_ai_findings_run_seq')
        batch_op.drop_index(batch_op.f('ix_ai_findings_building_id'))
    op.drop_table('ai_findings')
    with op.batch_alter_table('requirement_sets', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_requirement_sets_building_id'))
    op.drop_table('requirement_sets')

    if _pg():
        op.execute("DROP INDEX IF EXISTS ix_document_chunks_embedding_hnsw")
    with op.batch_alter_table('document_chunks', schema=None) as batch_op:
        batch_op.drop_column('embedding')
