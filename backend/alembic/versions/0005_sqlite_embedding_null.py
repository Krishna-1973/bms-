"""SQLite only: chunk embeddings that were stored as the JSON value null become SQL NULL, so chunks that were never
embedded are picked up by the indexer (and no longer counted as indexed). PostgreSQL stores vectors and is unaffected.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-08
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0005'
down_revision: Union[str, None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == 'sqlite':
        op.execute(sa.text("UPDATE document_chunks SET embedding = NULL, embedding_model = NULL WHERE embedding = 'null'"))


def downgrade() -> None:
    pass
