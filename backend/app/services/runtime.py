"""Process-wide runtime: the workflow runner and a thread pool for graph work."""

import logging
from concurrent.futures import ThreadPoolExecutor

from ai_workflows.graphs.runner import WorkflowRunner

log = logging.getLogger(__name__)
_runner: WorkflowRunner | None = None
pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="graph")


def runner() -> WorkflowRunner:
    global _runner
    if _runner is None:
        _runner = WorkflowRunner()
    return _runner


def set_runner(r: WorkflowRunner | None) -> None:
    global _runner
    _runner = r


def submit(fn, *args, **kwargs) -> None:
    """Run graph work off the request thread; progress reaches the UI over WebSocket."""

    def wrapped():
        try:
            fn(*args, **kwargs)
        except Exception:
            log.exception("background graph work failed")

    pool.submit(wrapped)
