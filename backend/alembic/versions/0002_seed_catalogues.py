"""Seed the methodology catalogues (20 strategies, AIRAH DA28 points, G36 points and §5 clauses) from engines/data.

Rows carry catalogue_version, the sha256 of the source JSON; a later data change seeds a new version beside this one.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-08
"""
import json
import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.services.catalogue_service import catalogue_rows, catalogue_version

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

class J(sa.types.TypeDecorator):
    """JSON / JSONB that can also be rendered inline, so `alembic upgrade --sql` (offline) can emit the seed rows."""

    impl = sa.JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(postgresql.JSONB(astext_type=sa.Text()))
        return dialect.type_descriptor(sa.JSON())

    def process_literal_param(self, value, dialect):
        return "'" + json.dumps(value, ensure_ascii=False).replace("'", "''") + "'"


def common() -> tuple:
    return (sa.column("id", sa.Uuid()), sa.column("created_at", sa.DateTime(timezone=True)),
            sa.column("updated_at", sa.DateTime(timezone=True)), sa.column("catalogue_version", sa.String))


strategies = sa.table("optimisation_strategies", *common(), sa.column("n", sa.Integer), sa.column("name", sa.String),
                      sa.column("domain", sa.String), sa.column("phase", sa.String), sa.column("saving", sa.String),
                      sa.column("logic", sa.Text), sa.column("guard", sa.Text), sa.column("fallback", sa.Text),
                      sa.column("kpi", sa.Text), sa.column("commissioning", sa.Text), sa.column("data", J))
airah = sa.table("airah_requirements", *common(), sa.column("tag", sa.String), sa.column("point_id", sa.String),
                 sa.column("description", sa.Text), sa.column("equipment", sa.String), sa.column("object_type", sa.String),
                 sa.column("direction", sa.String), sa.column("strategies", J), sa.column("data", J))
g36 = sa.table("ashrae_g36_requirements", *common(), sa.column("kind", sa.String), sa.column("code", sa.String),
               sa.column("section", sa.String), sa.column("description", sa.Text), sa.column("equipment", sa.String),
               sa.column("data", J))


def _stamp(rows: list[dict]) -> list[dict]:
    now = datetime.now(timezone.utc)
    return [{**r, "id": uuid.uuid4(), "created_at": now, "updated_at": now} for r in rows]


def upgrade() -> None:
    s, a, g = catalogue_rows()
    op.bulk_insert(strategies, _stamp(s))
    op.bulk_insert(airah, _stamp(a))
    op.bulk_insert(g36, _stamp(g))


def downgrade() -> None:
    ver = catalogue_version()
    for t in (g36, airah, strategies):
        op.execute(t.delete().where(t.c.catalogue_version == ver))
