"""Report template version: the layout version a detailed gap analysis was rendered with (null for the other report
kinds and for reports rendered before it was recorded).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-10
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0007'
down_revision: Union[str, None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('generated_reports', schema=None) as batch_op:
        batch_op.add_column(sa.Column('template_version', sa.String(length=40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('generated_reports', schema=None) as batch_op:
        batch_op.drop_column('template_version')
