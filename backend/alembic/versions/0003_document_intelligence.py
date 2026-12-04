"""Document intelligence: document tables and retrieval chunks, the AI task log, new document kinds and processing
statuses, descriptive building profile fields, equipment details and equipment links.

Existing documents with status 'processed' become 'extracted' (read, not yet embedded).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0003'
down_revision: Union[str, None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
TS = sa.DateTime(timezone=True)

OLD_KINDS = "kind IN ('electricity_bill', 'gas_bill', 'water_bill', 'manual', 'matrix_airah', 'matrix_g36', 'pointlist')"
NEW_KINDS = ("kind IN ('electricity_bill', 'gas_bill', 'water_bill', 'manual', 'matrix_airah', 'matrix_g36', 'pointlist', "
             "'functional_description', 'reference_standard', 'energy_audit', 'equipment_schedule', 'bms_export', "
             "'trend_log', 'other')")
OLD_STATUS = "status IN ('processing', 'processed', 'failed')"
NEW_STATUS = "status IN ('uploaded', 'processing', 'extracted', 'indexed', 'partial', 'failed', 'requires_review')"


def upgrade() -> None:
    op.create_table('document_chunks',
    sa.Column('building_id', sa.Uuid(), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=True),
    sa.Column('document_id', sa.Uuid(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('page', sa.Integer(), nullable=True),
    sa.Column('sheet', sa.String(length=120), nullable=True),
    sa.Column('cell_range', sa.String(length=40), nullable=True),
    sa.Column('section', sa.String(length=300), nullable=True),
    sa.Column('doc_kind', sa.String(length=30), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('frameworks', JSON, nullable=False),
    sa.Column('equipment', JSON, nullable=False),
    sa.Column('refs', JSON, nullable=False),
    sa.Column('token_estimate', sa.Integer(), nullable=False),
    sa.Column('embedding_model', sa.String(length=120), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TS, nullable=False),
    sa.Column('updated_at', TS, nullable=False),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_document_chunks_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['document_id'], ['building_documents.id'], name=op.f('fk_document_chunks_document_id_building_documents'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_document_chunks_project_id_projects'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_document_chunks'))
    )
    with op.batch_alter_table('document_chunks', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_document_chunks_building_id'), ['building_id'], unique=False)
        batch_op.create_index('ix_document_chunks_building_kind', ['building_id', 'doc_kind'], unique=False)
        batch_op.create_index('ix_document_chunks_document', ['document_id', 'ordinal'], unique=False)

    op.create_table('document_tables',
    sa.Column('building_id', sa.Uuid(), nullable=False),
    sa.Column('document_id', sa.Uuid(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('page', sa.Integer(), nullable=True),
    sa.Column('sheet', sa.String(length=120), nullable=True),
    sa.Column('cell_range', sa.String(length=40), nullable=True),
    sa.Column('n_rows', sa.Integer(), nullable=False),
    sa.Column('n_cols', sa.Integer(), nullable=False),
    sa.Column('rows', JSON, nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TS, nullable=False),
    sa.Column('updated_at', TS, nullable=False),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_document_tables_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['document_id'], ['building_documents.id'], name=op.f('fk_document_tables_document_id_building_documents'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_document_tables'))
    )
    with op.batch_alter_table('document_tables', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_document_tables_building_id'), ['building_id'], unique=False)
        batch_op.create_index('ix_document_tables_document', ['document_id', 'ordinal'], unique=False)

    op.create_table('ai_tasks',
    sa.Column('building_id', sa.Uuid(), nullable=True),
    sa.Column('run_id', sa.Uuid(), nullable=True),
    sa.Column('document_id', sa.Uuid(), nullable=True),
    sa.Column('task', sa.String(length=40), nullable=False),
    sa.Column('prompt_version', sa.String(length=20), nullable=False),
    sa.Column('model', sa.String(length=120), nullable=True),
    sa.Column('outcome', sa.String(length=12), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('prompt_tokens', sa.Integer(), nullable=True),
    sa.Column('completion_tokens', sa.Integer(), nullable=True),
    sa.Column('duration_ms', sa.Float(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('meta', JSON, nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', TS, nullable=False),
    sa.Column('updated_at', TS, nullable=False),
    sa.CheckConstraint("outcome IN ('ok', 'invalid', 'rejected', 'error', 'unavailable')", name=op.f('ck_ai_tasks_outcome')),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_ai_tasks_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['document_id'], ['building_documents.id'], name=op.f('fk_ai_tasks_document_id_building_documents'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['run_id'], ['analysis_runs.id'], name=op.f('fk_ai_tasks_run_id_analysis_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ai_tasks'))
    )
    with op.batch_alter_table('ai_tasks', schema=None) as batch_op:
        batch_op.create_index('ix_ai_tasks_building_created', ['building_id', 'created_at'], unique=False)

    op.create_table('equipment_point_links',
    sa.Column('building_id', sa.Uuid(), nullable=False),
    sa.Column('equipment_id', sa.Uuid(), nullable=False),
    sa.Column('tag', sa.String(length=80), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_equipment_point_links_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['equipment_id'], ['equipment_inventory.id'], name=op.f('fk_equipment_point_links_equipment_id_equipment_inventory'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_equipment_point_links')),
    sa.UniqueConstraint('equipment_id', 'tag', name=op.f('uq_equipment_point_links_equipment_id_tag'))
    )
    with op.batch_alter_table('equipment_point_links', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_equipment_point_links_building_id'), ['building_id'], unique=False)

    op.create_table('equipment_strategy_links',
    sa.Column('building_id', sa.Uuid(), nullable=False),
    sa.Column('equipment_id', sa.Uuid(), nullable=False),
    sa.Column('strategy_n', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.CheckConstraint('strategy_n >= 1 AND strategy_n <= 20', name=op.f('ck_equipment_strategy_links_strategy_n')),
    sa.ForeignKeyConstraint(['building_id'], ['buildings.id'], name=op.f('fk_equipment_strategy_links_building_id_buildings'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['equipment_id'], ['equipment_inventory.id'], name=op.f('fk_equipment_strategy_links_equipment_id_equipment_inventory'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_equipment_strategy_links')),
    sa.UniqueConstraint('equipment_id', 'strategy_n', name=op.f('uq_equipment_strategy_links_equipment_id_strategy_n'))
    )
    with op.batch_alter_table('equipment_strategy_links', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_equipment_strategy_links_building_id'), ['building_id'], unique=False)

    # statuses: drop the old checks, move 'processed' to 'extracted', then add the new checks
    with op.batch_alter_table('building_documents', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_building_documents_kind'), type_='check')
        batch_op.drop_constraint(op.f('ck_building_documents_status'), type_='check')
        batch_op.alter_column('kind', existing_type=sa.VARCHAR(length=20), type_=sa.String(length=30), existing_nullable=False)
        batch_op.alter_column('status', existing_type=sa.VARCHAR(length=12), type_=sa.String(length=16), existing_nullable=False)
    op.execute("UPDATE building_documents SET status = 'extracted' WHERE status = 'processed'")
    with op.batch_alter_table('building_documents', schema=None) as batch_op:
        batch_op.create_check_constraint(op.f('ck_building_documents_kind'), sa.text(NEW_KINDS))
        batch_op.create_check_constraint(op.f('ck_building_documents_status'), sa.text(NEW_STATUS))

    with op.batch_alter_table('building_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('address', sa.String(length=300), nullable=True))
        batch_op.add_column(sa.Column('building_type', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('floors', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('occupancy', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('energy_sources', JSON, nullable=False, server_default=sa.text("'[]'")))
        batch_op.add_column(sa.Column('hvac_system_types', JSON, nullable=False, server_default=sa.text("'[]'")))
        batch_op.add_column(sa.Column('bms_platform', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('control_systems', sa.String(length=300), nullable=True))
        batch_op.create_check_constraint(op.f('ck_building_profiles_floors'), sa.text('floors IS NULL OR (floors >= 0 AND floors <= 500)'))

    with op.batch_alter_table('equipment_inventory', schema=None) as batch_op:
        batch_op.add_column(sa.Column('equipment_code', sa.String(length=60), nullable=True))
        batch_op.add_column(sa.Column('location', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('manufacturer', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('sheet', sa.String(length=120), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('equipment_inventory', schema=None) as batch_op:
        batch_op.drop_column('sheet')
        batch_op.drop_column('manufacturer')
        batch_op.drop_column('location')
        batch_op.drop_column('equipment_code')

    with op.batch_alter_table('building_profiles', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_building_profiles_floors'), type_='check')
        batch_op.drop_column('control_systems')
        batch_op.drop_column('bms_platform')
        batch_op.drop_column('hvac_system_types')
        batch_op.drop_column('energy_sources')
        batch_op.drop_column('occupancy')
        batch_op.drop_column('floors')
        batch_op.drop_column('building_type')
        batch_op.drop_column('address')

    with op.batch_alter_table('building_documents', schema=None) as batch_op:
        batch_op.drop_constraint(op.f('ck_building_documents_kind'), type_='check')
        batch_op.drop_constraint(op.f('ck_building_documents_status'), type_='check')
    op.execute("UPDATE building_documents SET status = 'processed' WHERE status NOT IN ('processing', 'failed')")
    op.execute("DELETE FROM building_documents WHERE kind NOT IN "
               "('electricity_bill', 'gas_bill', 'water_bill', 'manual', 'matrix_airah', 'matrix_g36', 'pointlist')")
    with op.batch_alter_table('building_documents', schema=None) as batch_op:
        batch_op.alter_column('status', existing_type=sa.String(length=16), type_=sa.VARCHAR(length=12), existing_nullable=False)
        batch_op.alter_column('kind', existing_type=sa.String(length=30), type_=sa.VARCHAR(length=20), existing_nullable=False)
        batch_op.create_check_constraint(op.f('ck_building_documents_kind'), sa.text(OLD_KINDS))
        batch_op.create_check_constraint(op.f('ck_building_documents_status'), sa.text(OLD_STATUS))

    with op.batch_alter_table('equipment_strategy_links', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_equipment_strategy_links_building_id'))
    op.drop_table('equipment_strategy_links')
    with op.batch_alter_table('equipment_point_links', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_equipment_point_links_building_id'))
    op.drop_table('equipment_point_links')
    with op.batch_alter_table('ai_tasks', schema=None) as batch_op:
        batch_op.drop_index('ix_ai_tasks_building_created')
    op.drop_table('ai_tasks')
    with op.batch_alter_table('document_tables', schema=None) as batch_op:
        batch_op.drop_index('ix_document_tables_document')
        batch_op.drop_index(batch_op.f('ix_document_tables_building_id'))
    op.drop_table('document_tables')
    with op.batch_alter_table('document_chunks', schema=None) as batch_op:
        batch_op.drop_index('ix_document_chunks_document')
        batch_op.drop_index('ix_document_chunks_building_kind')
        batch_op.drop_index(batch_op.f('ix_document_chunks_building_id'))
    op.drop_table('document_chunks')
