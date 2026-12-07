"""FastAPI app factory and startup (design §4.1, §10.5)."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai_workflows.observability import events
from ai_workflows.observability.langfuse_client import get_langfuse, shutdown_tracing
from ai_workflows.persistence.db import init_db
from ai_workflows.tools.routing.transit import load_graph_from_db
from backend.app.poller import poller
from backend.app.realtime.hub import hub
from backend.app.routes import dev, imports, inbox, rfps, settings, shippers, steps
from backend.app.services import runtime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    graph = load_graph_from_db()  # routing reads this in-memory graph, never the flights table
    logging.getLogger(__name__).info(
        "Transit graph: %d flights from %d valid table(s)", graph.flight_count, len(graph.tables)
    )
    hub.bind(asyncio.get_running_loop())
    events.subscribe(hub.publish)
    try:
        runtime.runner()  # build the graph and the PostgreSQL checkpointer once
        get_langfuse()  # Langfuse if keys are set; otherwise logs where the local trace file is
        poller.start()
        yield
    finally:
        # Runs on normal shutdown, on cancellation, and if a startup step above fails. Each call is safe
        # even if its matching start step never ran.
        poller.stop()
        shutdown_tracing()
        events.unsubscribe(hub.publish)


def create_app() -> FastAPI:
    app = FastAPI(title="AirQuote API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    for r in (
        imports.router,
        inbox.router,
        settings.router,
        settings.config_router,
        rfps.router,
        shippers.router,
        steps.router,
        dev.router,
    ):
        app.include_router(r)

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "poller": poller.state, "poller_error": poller.last_error, "last_poll": poller.last_poll}

    return app


app = create_app()
