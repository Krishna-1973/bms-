from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings


@lru_cache
def get_engine() -> Engine:
    url = get_settings().database_url
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn: Any, _: Any) -> None:  # SQLite ignores foreign keys (and ON DELETE CASCADE) unless asked
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
            if ":memory:" not in url:  # readers do not block the writer (background AI tasks run beside requests)
                dbapi_conn.execute("PRAGMA journal_mode=WAL")

        return engine
    return create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20)


@lru_cache
def session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def track_stored_object(db: Session, key: str) -> None:
    """Remember an object written to storage in this unit of work so a rollback removes it again."""
    db.info.setdefault("stored_objects", []).append(key)


def on_commit(db: Session, fn: Callable[[], None]) -> None:
    """Run fn after the unit of work commits (e.g. delete stored files of a deleted building); dropped on rollback."""
    db.info.setdefault("post_commit", []).append(fn)


def _committed(db: Session) -> None:
    db.info.pop("stored_objects", None)
    for fn in db.info.pop("post_commit", []):
        try:
            fn()
        except Exception:  # noqa: BLE001 - the data change is committed; cleanup failures are only logged
            import logging
            logging.getLogger("bvd").exception("post-commit action failed")


def _rollback(db: Session) -> None:
    db.rollback()
    db.info.pop("post_commit", None)
    keys = db.info.pop("stored_objects", [])
    if keys:
        from ..services.storage import get_storage
        st = get_storage()
        for k in keys:
            try:
                st.delete(k)
            except Exception:  # noqa: BLE001 - best effort; an orphan object is harmless and never referenced
                logging.getLogger("bvd.storage").warning("could not remove orphaned object after rollback", exc_info=True)


def get_db() -> Iterator[Session]:
    """Request-scoped unit of work: commits when the endpoint returns, rolls back if it raises."""
    db = session_factory()()
    try:
        yield db
        db.commit()
    except BaseException:
        _rollback(db)
        raise
    else:
        _committed(db)
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """The same unit of work for code outside a request (Celery tasks, scripts)."""
    db = session_factory()()
    try:
        yield db
        db.commit()
    except BaseException:
        _rollback(db)
        raise
    else:
        _committed(db)
    finally:
        db.close()
