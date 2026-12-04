"""Report pairs and review: the engine / catalogue version and headline figures a report was rendered with (so the
executive and detailed reports of one analysis can be compared), the PDF page count and engine, and the review step
before approval.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-10
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0006'
down_revision: Union[str, None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.batch_alter_table('generated_reports', schema=None) as batch_op:
        batch_op.add_column(sa.Column('reviewed_by', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('reviewed_at', TS, nullable=True))
        batch_op.add_column(sa.Column('calc_version', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('kpis', JSON, nullable=False, server_default=sa.text("'{}'")))
        batch_op.add_column(sa.Column('page_count', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('pdf_engine', sa.String(length=20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('generated_reports', schema=None) as batch_op:
        batch_op.drop_column('pdf_engine')
        batch_op.drop_column('page_count')
        batch_op.drop_column('kpis')
        batch_op.drop_column('calc_version')
        batch_op.drop_column('reviewed_at')
        batch_op.drop_column('reviewed_by')
