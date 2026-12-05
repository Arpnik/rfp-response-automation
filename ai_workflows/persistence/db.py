"""Database engine and sessions. PostgreSQL in normal use; SQLite for quick local tests (design §4.1)."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

import models.db.tables  # noqa: F401  (registers every table)
from models.config.settings import get_settings


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    url = url or get_settings().database_url
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs = {"connect_args": {"check_same_thread": False}}
    return create_engine(url, **kwargs)


_override: Engine | None = None


def set_engine(engine: Engine | None) -> None:
    """Tests point the whole app at another database."""
    global _override
    _override = engine


def engine() -> Engine:
    return _override or get_engine()


def init_db() -> None:
    SQLModel.metadata.create_all(engine())


@contextmanager
def session_scope() -> Iterator[Session]:
    """One unit of work. Commits on success, rolls back on error."""
    with Session(engine(), expire_on_commit=False) as s:
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
