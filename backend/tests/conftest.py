import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from ai_workflows.graphs.runner import WorkflowRunner
from ai_workflows.integrations.email import outbox
from ai_workflows.llm.client import set_llm_factory
from ai_workflows.tests.conftest import APP, sqlite_db  # noqa: F401  (autouse DB fixture)
from ai_workflows.tests.fakes import FakeLLM, FakeSender, smart_responder
from backend.app.services import runtime


@pytest.fixture
def client(monkeypatch):
    set_llm_factory(lambda: FakeLLM(smart_responder))
    sender = FakeSender(APP)
    outbox.set_sender_factory(lambda: sender)
    runtime.set_runner(WorkflowRunner(InMemorySaver()))
    monkeypatch.setattr(runtime, "submit", lambda fn, *a, **k: fn(*a, **k))  # run graph work inline
    from backend.app.main import create_app

    with TestClient(create_app()) as c:
        c.sender = sender
        yield c
    runtime.set_runner(None)
