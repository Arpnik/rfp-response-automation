"""Langfuse Cloud tracing (design §7.3). A no-op when keys are missing, so tests and offline runs work."""

import contextvars
import logging
import uuid
from contextlib import contextmanager, suppress
from functools import lru_cache
from typing import Any

from models.config.settings import get_settings

log = logging.getLogger(__name__)

_current_trace: contextvars.ContextVar[Any] = contextvars.ContextVar("langfuse_trace", default=None)


@lru_cache
def get_langfuse():
    s = get_settings()
    if not s.langfuse_enabled:
        return None
    try:
        from langfuse import Langfuse

        return Langfuse(public_key=s.langfuse_public_key, secret_key=s.langfuse_secret_key, host=s.langfuse_host)
    except Exception as e:  # tracing must never break the app
        log.warning("Langfuse disabled: %s", e)
        return None


@contextmanager
def trace_run(name: str, session_id: str | None, metadata: dict[str, Any] | None = None):
    """One trace per graph run or inbox poll; session_id groups every run of one RFP."""
    lf = get_langfuse()
    trace = None
    if lf is not None:
        try:
            trace = lf.trace(id=str(uuid.uuid4()), name=name, session_id=session_id, metadata=metadata or {})
        except Exception as e:
            log.warning("Langfuse trace failed: %s", e)
    token = _current_trace.set(trace)
    try:
        yield trace
    finally:
        _current_trace.reset(token)
        if lf is not None:
            with suppress(Exception):
                lf.flush()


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
        log.debug("Langfuse span failed: %s", e)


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
        log.debug("Langfuse generation failed: %s", e)
