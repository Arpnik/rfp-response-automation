"""Start, resume, and inspect RFP graph runs. Persists state through a LangGraph checkpointer (D3).

PostgreSQL in normal use; an in-memory saver in tests. Each RFP is its own thread (D4); runs of one
thread are serialized with a lock so a poller resume and a reviewer decision can't interleave.
"""

import logging
import threading
from collections import defaultdict
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlmodel import select

from ai_workflows.graphs.rfp_graph import build_graph
from ai_workflows.observability.langfuse_client import trace_run
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from models.config.settings import get_settings
from models.db.tables import Rfp
from models.domain.enums import Actor, StepStatus

log = logging.getLogger(__name__)


def postgres_checkpointer(url: str) -> BaseCheckpointSaver:
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    conninfo = url.replace("postgresql+psycopg://", "postgresql://")
    pool = ConnectionPool(
        conninfo,
        max_size=10,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        check=ConnectionPool.check_connection,  # drop connections the database closed (e.g. after a restart)
        open=True,
    )
    saver = PostgresSaver(pool)  # type: ignore[arg-type]  # rows are dicts via row_factory
    saver.setup()
    return saver


def default_checkpointer() -> BaseCheckpointSaver:
    url = get_settings().database_url
    if url.startswith("postgresql"):
        return postgres_checkpointer(url)
    return InMemorySaver()


class WorkflowRunner:
    def __init__(self, checkpointer: BaseCheckpointSaver | None = None):
        self.graph = build_graph().compile(checkpointer=checkpointer or default_checkpointer())
        self._locks: dict[str, threading.Lock] = defaultdict(threading.Lock)

    @staticmethod
    def _config(rfp_ref: str) -> RunnableConfig:
        return {"configurable": {"thread_id": rfp_ref}, "recursion_limit": 500}

    def _run(self, rfp_ref: str, payload: Any, label: str) -> dict[str, Any]:
        with self._locks[rfp_ref], trace_run(f"rfp_graph.{label}", session_id=rfp_ref):
            try:
                self.graph.invoke(payload, self._config(rfp_ref))
            except Exception as e:
                log.exception("graph run failed for %s", rfp_ref)
                failed_at: list[str] = []
                try:  # LangGraph keeps the failing node as "next", so a retry resumes there
                    failed_at = list(self.graph.get_state(self._config(rfp_ref)).next)
                except Exception:
                    failed_at = []
                with session_scope() as s:
                    rfp = s.exec(select(Rfp).where(Rfp.rfp_ref == rfp_ref)).first()
                    if rfp:
                        rfp.waiting_on = "error"
                record_step(
                    "runner",
                    "error",
                    actor=Actor.SYSTEM,
                    status=StepStatus.ERROR,
                    source_ref=f"rfp:{rfp_ref}",
                    thread_ref=rfp_ref,
                    reasoning=f"The run paused on an error and the reviewer is alerted: "
                    f"{type(e).__name__}: {e}. Use 'Retry' after fixing the cause.",
                    output={"failed_node": failed_at[0] if failed_at else None, "error": f"{type(e).__name__}: {e}"},
                )
            return self.status(rfp_ref)

    def start(self, rfp_ref: str, rfp_id: int) -> dict[str, Any]:
        record_step(
            "runner",
            "start",
            actor=Actor.SYSTEM,
            status=StepStatus.RUNNING,
            source_ref=f"rfp:{rfp_ref}",
            thread_ref=rfp_ref,
            reasoning=f"Started the RFP graph on thread {rfp_ref}.",
        )
        return self._run(rfp_ref, {"rfp_ref": rfp_ref, "rfp_id": rfp_id}, "start")

    def resume(self, rfp_ref: str, value: dict[str, Any] | None = None) -> dict[str, Any]:
        """Resume an interrupted run: after a recorded checkpoint decision, a linked email, or an action."""
        if not self.is_interrupted(rfp_ref):
            return self.status(rfp_ref)
        return self._run(rfp_ref, Command(resume=value or {"nudge": True}), "resume")

    def resume_if_waiting(self, rfp_ref: str, label: str, value: dict[str, Any] | None = None) -> bool:
        """Resume only if the thread is paused waiting for this kind of email (never at a human checkpoint)."""
        if any(w.get("waiting") == label for w in self.waiting_for(rfp_ref)):
            self._run(rfp_ref, Command(resume=value or {"nudge": True}), f"resume:{label}")
            return True
        return False

    def resume_checkpoint(self, rfp_ref: str, checkpoint_id: int) -> dict[str, Any]:
        """Resume after a recorded decision, only if the thread is paused at that checkpoint."""
        if any(w.get("checkpoint_id") == checkpoint_id for w in self.waiting_for(rfp_ref)):
            return self._run(rfp_ref, Command(resume={"checkpoint_id": checkpoint_id}), "resume:checkpoint")
        return self.status(rfp_ref)

    def retry(self, rfp_ref: str) -> dict[str, Any]:
        """Continue from the last persisted checkpoint after an error (§15: backend restarts, API errors)."""
        return self._run(rfp_ref, None, "retry")

    def is_interrupted(self, rfp_ref: str) -> bool:
        snap = self.graph.get_state(self._config(rfp_ref))
        return bool(snap and snap.interrupts)

    def waiting_for(self, rfp_ref: str) -> list[dict[str, Any]]:
        snap = self.graph.get_state(self._config(rfp_ref))
        return [i.value for i in (snap.interrupts if snap else [])]

    def values(self, rfp_ref: str) -> dict[str, Any]:
        """The run's current state (empty if it never started)."""
        snap = self.graph.get_state(self._config(rfp_ref))
        if snap is None or not snap.values:
            return {}
        return snap.values if isinstance(snap.values, dict) else snap.values.model_dump()

    def status(self, rfp_ref: str) -> dict[str, Any]:
        snap = self.graph.get_state(self._config(rfp_ref))
        if snap is None or not snap.values:
            return {"rfp_ref": rfp_ref, "started": False}
        values = snap.values if isinstance(snap.values, dict) else snap.values.model_dump()
        return {
            "rfp_ref": rfp_ref,
            "started": True,
            "next": list(snap.next),
            "interrupts": [i.value for i in snap.interrupts],
            "finished": not snap.next,
            "outcome": values.get("outcome"),
        }
