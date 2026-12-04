"""Migrations on a clean database: upgrade, schema matches the models, downgrade, upgrade again. Postgres DDL is checked
offline (SQL generation); running it against a live Postgres is part of the docker compose check."""
import io
from contextlib import redirect_stdout
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from alembic import command

BACKEND = Path(__file__).resolve().parents[1]


def _tables() -> set[str]:
    from app.models import Base
    return set(Base.metadata.tables)


def _cfg(url: str) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture()
def clean_url(tmp_path):
    return "sqlite:///" + str(tmp_path / "migrate.db").replace("\\", "/")


def test_upgrade_downgrade_upgrade(clean_url):
    from app.models import Base
    from app.services import catalogue_service

    cfg = _cfg(clean_url)
    command.upgrade(cfg, "head")
    eng = create_engine(clean_url)
    try:
        tables = _tables()
        assert len(tables) >= 20
        missing = tables - set(inspect(eng).get_table_names())
        assert not missing, missing
        with eng.connect() as c:
            diff = compare_metadata(MigrationContext.configure(c, opts={"render_as_batch": True}), Base.metadata)
            assert diff == [], diff
            assert c.execute(text("SELECT count(*) FROM optimisation_strategies")).scalar() == 20
        from sqlalchemy.orm import Session
        with Session(eng) as s:
            assert catalogue_service.is_seeded(s)

        command.downgrade(cfg, "base")
        assert set(inspect(eng).get_table_names()) <= {"alembic_version"}

        command.upgrade(cfg, "head")
        assert tables <= set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def test_postgres_ddl_generates_offline():
    buf = io.StringIO()
    with redirect_stdout(buf):
        command.upgrade(_cfg("postgresql+psycopg://bvd:x@localhost:5432/bvd"), "head", sql=True)
    sql = buf.getvalue()
    assert "CREATE TABLE buildings" in sql and "UUID" in sql and "JSONB" in sql
    assert "INSERT INTO optimisation_strategies" in sql
