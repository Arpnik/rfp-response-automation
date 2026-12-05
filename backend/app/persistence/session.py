"""FastAPI dependency for a database session. The engine lives in ai_workflows.persistence (shared with the graph)."""

from collections.abc import Iterator

from sqlmodel import Session

from ai_workflows.persistence.db import engine


def get_session() -> Iterator[Session]:
    with Session(engine(), expire_on_commit=False) as s:
        yield s
