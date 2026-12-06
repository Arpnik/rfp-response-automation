"""Tracing (design §7.3): Langfuse Cloud when its keys are set, otherwise a rolling local log file.

Langfuse is optional. With no keys (or if Langfuse can't start), every trace, span, and generation is
written as one JSON line to TRACE_LOG_DIR/traces.log, rotated by size, so nothing is lost and nothing
errors. Tracing never breaks the app: every failure here is caught and logged.
"""

import contextvars
import json
import logging
import time
import uuid
from contextlib import ExitStack, contextmanager, suppress
from datetime import UTC, datetime
from functools import lru_cache
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from models.config.settings import get_settings

log = logging.getLogger(__name__)

_current_trace: contextvars.ContextVar[Any] = contextvars.ContextVar("langfuse_trace", default=None)


TRACE_LOG_NAME = "traces.log"
MAX_FIELD_CHARS = 20_000  # long prompts and outputs are cut so one line stays readable


@lru_cache
def get_langfuse():
    s = get_settings()
    if not s.langfuse_enabled:
        log.info("Langfuse keys not set; traces go to %s", trace_log_path())
        return None
    try:
        from langfuse import Langfuse

        client = Langfuse(public_key=s.langfuse_public_key, secret_key=s.langfuse_secret_key, host=s.langfuse_host)
        # The SDK sends in the background and only logs failures, so check the keys and host once up front:
        # a wrong region or key would otherwise drop every trace silently.
        client.auth_check()
        log.info("Langfuse connected at %s", s.langfuse_host)
        _status["error"] = None
        return client
    except Exception as e:  # tracing must never break the app
        reason = _short(e)
        _status["error"] = f"Langfuse at {s.langfuse_host} refused the keys or couldn't be reached: {reason}"
        log.warning("%s; traces go to %s", _status["error"], trace_log_path())
        return None


_status: dict[str, str | None] = {"error": None}


def _short(e: Exception) -> str:
    text = str(e).splitlines()[0] if str(e) else type(e).__name__
    return text[:200]


def tracing_error() -> str | None:
    """Why Langfuse is not in use although keys are set (shown in the UI), or None."""
    get_langfuse()
    return _status["error"]


def reset_tracing() -> None:
    """Forget the cached Langfuse client and log file (after settings change, e.g. in tests)."""
    get_langfuse.cache_clear()
    _local_logger.cache_clear()
    _status["error"] = None


def tracing_mode() -> str:
    """'langfuse' or 'local' (the rolling log file)."""
    return "langfuse" if get_langfuse() is not None else "local"


def trace_log_path() -> Path:
    return get_settings().trace_log_dir / TRACE_LOG_NAME


@lru_cache
def _local_logger() -> logging.Logger:
    s = get_settings()
    lg = logging.getLogger("rfp.traces")
    lg.setLevel(logging.INFO)
    lg.propagate = False
    for h in list(lg.handlers):  # settings changed (tests): drop the old file
        lg.removeHandler(h)
        h.close()
    try:
        s.trace_log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            trace_log_path(),
            maxBytes=int(s.trace_log_max_mb * 1024 * 1024),
            backupCount=s.trace_log_backups,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(message)s"))
        lg.addHandler(handler)
    except OSError as e:
        log.warning("Can't open the trace log in %s (%s); traces go to the app log instead.", s.trace_log_dir, e)
        lg.propagate = True
    return lg


def _clip(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= MAX_FIELD_CHARS else value[:MAX_FIELD_CHARS] + f"… [{len(value)} chars]"
    if isinstance(value, dict):
        return {k: _clip(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clip(v) for v in value]
    return value


class _Ended:
    def end(self) -> None:
        return None


class LocalTrace:
    """Same calls as a Langfuse trace (span, generation), written as JSON lines to the rolling log."""

    def __init__(self, name: str, session_id: str | None, metadata: dict[str, Any] | None):
        self.id = str(uuid.uuid4())
        self.name = name
        self.session_id = session_id
        self._started = time.monotonic()
        self._write("trace", name, metadata=metadata or {})

    def _write(self, kind: str, name: str, **fields: Any) -> None:
        try:
            record = {
                "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "kind": kind,
                "trace_id": self.id,
                "session_id": self.session_id,
                "trace": self.name,
                "name": name,
                **{k: _clip(v) for k, v in fields.items() if v is not None},
            }
            _local_logger().info(json.dumps(record, default=str, ensure_ascii=False))
        except Exception as e:  # tracing must never break the app
            log.debug("Local trace write failed: %s", e)

    def span(self, *, name: str, input: Any = None, output: Any = None, metadata=None, level: str = "DEFAULT"):
        self._write("span", name, input=input, output=output, metadata=metadata, level=level)
        return _Ended()

    def generation(self, *, name: str, model: str, model_parameters, input, output, usage=None, metadata=None):
        self._write(
            "generation",
            name,
            model=model,
            model_parameters=model_parameters,
            input=input,
            output=output,
            usage=usage,
            metadata=metadata,
        )
        return _Ended()

    def end(self) -> None:
        self._write("trace_end", self.name, duration_ms=round((time.monotonic() - self._started) * 1000))


_LEVELS = {"DEBUG", "DEFAULT", "WARNING", "ERROR"}


class LangfuseRun:
    """One run traced in Langfuse (SDK 5, OpenTelemetry): a root span with child observations."""

    def __init__(self, root: Any):
        self.root = root
        self.id: str = root.trace_id

    def span(self, *, name: str, input: Any = None, output: Any = None, metadata=None, level: str = "DEFAULT"):
        return self.root.start_observation(
            name=name,
            as_type="span",
            input=input,
            output=output,
            metadata=metadata,
            level=level if level in _LEVELS else None,
        )

    def generation(self, *, name: str, model: str, model_parameters, input, output, usage=None, metadata=None):
        return self.root.start_observation(
            name=name,
            as_type="generation",
            model=model,
            model_parameters=model_parameters,
            input=input,
            output=output,
            usage_details=usage,
            metadata=metadata,
        )


def _ascii(value: str | None) -> str | None:
    # Langfuse requires US-ASCII session IDs of at most 200 characters.
    return value.encode("ascii", "ignore").decode()[:200] if value else None


@contextmanager
def trace_run(name: str, session_id: str | None, metadata: dict[str, Any] | None = None):
    """One trace per graph run or inbox poll; session_id (the RFP reference) groups every run of one RFP."""
    lf = get_langfuse()
    trace: Any = None
    stack = ExitStack()
    if lf is not None:
        try:
            from langfuse import propagate_attributes

            root = stack.enter_context(
                lf.start_as_current_observation(name=name, as_type="span", metadata=metadata or {})
            )
            stack.enter_context(propagate_attributes(session_id=_ascii(session_id), trace_name=name))
            trace = LangfuseRun(root)
        except Exception as e:
            with suppress(Exception):
                stack.close()
            stack = ExitStack()
            log.warning("Langfuse trace failed (%s); this run is traced to %s", e, trace_log_path())
            trace = None
    if trace is None:
        trace = LocalTrace(name, session_id, metadata)
    token = _current_trace.set(trace)
    try:
        yield trace
    except BaseException as e:
        if isinstance(trace, LangfuseRun):
            with suppress(Exception):
                trace.root.update(level="ERROR", status_message=f"{type(e).__name__}: {e}"[:500])
        raise
    finally:
        _current_trace.reset(token)
        if isinstance(trace, LocalTrace):
            trace.end()
        else:
            with suppress(Exception):
                stack.close()  # ends the root span; the SDK exports in the background


def shutdown_tracing() -> None:
    """Send anything still buffered to Langfuse (call on app shutdown)."""
    if get_langfuse.cache_info().currsize:
        lf = get_langfuse()
        if lf is not None:
            with suppress(Exception):
                lf.shutdown()


def current_trace_id() -> str | None:
    t = _current_trace.get()
    return getattr(t, "id", None) if t is not None else None


def emit_span(
    name: str, *, input: Any = None, output: Any = None, metadata: dict[str, Any] | None = None, level: str = "DEFAULT"
) -> None:
    t = _current_trace.get()
    if t is None:
        return
    try:
        t.span(name=name, input=input, output=output, metadata=metadata or {}, level=level).end()
    except Exception as e:
        log.debug("Trace span failed: %s", e)


def emit_generation(
    name: str,
    *,
    model: str,
    model_parameters: dict[str, Any],
    input: Any,
    output: Any,
    usage: dict[str, int] | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    t = _current_trace.get()
    if t is None:
        return
    try:
        t.generation(
            name=name,
            model=model,
            model_parameters=model_parameters,
            input=input,
            output=output,
            usage=usage,
            metadata=metadata or {},
        ).end()
    except Exception as e:
        log.debug("Trace generation failed: %s", e)
