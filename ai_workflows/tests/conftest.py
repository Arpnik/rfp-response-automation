import pytest
from sqlmodel import SQLModel, create_engine

from ai_workflows.integrations.email import outbox
from ai_workflows.llm import client as llm_client
from ai_workflows.observability.langfuse_client import reset_tracing
from ai_workflows.persistence import db
from ai_workflows.tools.routing.transit import transit_graph
from models.config.settings import get_settings

APP, PRICING = "app@carrier.test", "pricing@carrier.test"


@pytest.fixture(autouse=True)
def sqlite_db(tmp_path, monkeypatch):
    """Every test gets a fresh SQLite database, temp storage, test addresses, and no real LLM or email."""
    for k, v in {
        "APP_EMAIL": APP,
        "PRICING_EMAIL": PRICING,
        "STORAGE_DIR": str(tmp_path / "storage"),
        "TRACE_LOG_DIR": str(tmp_path / "logs"),
        "LANGFUSE_PUBLIC_KEY": "",
        "LANGFUSE_SECRET_KEY": "",
        "TRIAGE_MIN_CONFIDENCE": "0.85",
        "DATABASE_URL": f"sqlite:///{tmp_path / 'test.db'}",
    }.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    reset_tracing()
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    db.set_engine(engine)
    transit_graph.reset()  # the in-memory routing graph belongs to this test's database
    yield engine
    db.set_engine(None)
    transit_graph.reset()
    llm_client.set_llm_factory(None)
    outbox.set_sender_factory(None)
    get_settings.cache_clear()
    reset_tracing()
