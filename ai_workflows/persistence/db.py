"""Database engine and sessions. PostgreSQL in normal use; SQLite for quick local tests (design §4.1)."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import inspect, text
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


# Columns added after release. There are no migrations yet, so a missing nullable column is added on startup
# and existing data is kept (create_all only creates missing tables).
ADDED_COLUMNS = [
    ("proposal_lane", "decline_reason", "VARCHAR"),
    ("import_job", "source_text", "TEXT"),
    ("import_job", "extraction", "JSON"),
    ("email_message", "body_html", "TEXT"),
    ("proposal", "body_html", "TEXT"),
]


def init_db() -> None:
    SQLModel.metadata.create_all(engine())
    insp = inspect(engine())
    with engine().begin() as conn:
        for table, column, sql_type in ADDED_COLUMNS:
            if column not in {c["name"] for c in insp.get_columns(table)}:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))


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
