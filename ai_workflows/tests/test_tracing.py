"""Langfuse is optional (design §7.3): without keys, traces go to a rolling local log and nothing errors."""

import json

from ai_workflows.observability import langfuse_client as lf
from models.config.settings import get_settings


def _lines(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def test_no_keys_means_local_log(tmp_path):
    assert lf.get_langfuse() is None and lf.tracing_mode() == "local"
    with lf.trace_run("rfp_run", "RFP-ABCD", {"start": "ingest"}) as trace:
        tid = lf.current_trace_id()
        lf.emit_span("ingest", input={"file": "rfp.xlsx"}, output={"lanes": 3})
        lf.emit_generation(
            "llm:requirements",
            model="claude-sonnet-5-5",
            model_parameters={"effort": "medium"},
            input="prompt",
            output={"services": []},
            usage={"input": 10, "output": 5},
        )
    assert tid == trace.id and lf.current_trace_id() is None
    rows = _lines(tmp_path / "logs" / "traces.log")
    assert [r["kind"] for r in rows] == ["trace", "span", "generation", "trace_end"]
    assert {r["trace_id"] for r in rows} == {tid}
    assert all(r["session_id"] == "RFP-ABCD" for r in rows)
    assert rows[1]["output"] == {"lanes": 3} and rows[2]["model"] == "claude-sonnet-5-5"
    assert "duration_ms" in rows[3]


def test_log_rotates_by_size(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACE_LOG_MAX_MB", "0.001")  # ~1 KB
    monkeypatch.setenv("TRACE_LOG_BACKUPS", "2")
    get_settings.cache_clear()
    lf.reset_tracing()
    for i in range(40):
        with lf.trace_run(f"run{i}", None):
            lf.emit_span("step", output="x" * 200)
    files = sorted(p.name for p in (tmp_path / "logs").iterdir())
    assert files == ["traces.log", "traces.log.1", "traces.log.2"]


def test_long_fields_are_clipped(tmp_path):
    with lf.trace_run("run", None):
        lf.emit_span("big", input="y" * (lf.MAX_FIELD_CHARS + 500))
    span = next(r for r in _lines(tmp_path / "logs" / "traces.log") if r["kind"] == "span")
    assert span["input"].endswith(f"[{lf.MAX_FIELD_CHARS + 500} chars]")


def test_unwritable_log_dir_does_not_break_the_app(tmp_path, monkeypatch):
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file in the way")
    monkeypatch.setenv("TRACE_LOG_DIR", str(blocker / "logs"))
    get_settings.cache_clear()
    lf.reset_tracing()
    with lf.trace_run("run", "RFP-X"):
        lf.emit_span("still fine")
    assert lf.current_trace_id() is None


def test_langfuse_failure_falls_back_to_local_log(tmp_path, monkeypatch):
    class Broken:
        def auth_check(self):
            return True

        def start_as_current_observation(self, **_):
            raise RuntimeError("network down")

        def shutdown(self):
            pass

    monkeypatch.setattr("langfuse.Langfuse", lambda **_: Broken())
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    get_settings.cache_clear()
    lf.reset_tracing()
    assert lf.tracing_mode() == "langfuse"
    with lf.trace_run("run", "RFP-Y") as trace:
        lf.emit_span("step")
    assert isinstance(trace, lf.LocalTrace)
    assert [r["kind"] for r in _lines(tmp_path / "logs" / "traces.log")] == ["trace", "span", "trace_end"]


def test_wrong_keys_or_region_fall_back_with_a_reason(tmp_path, monkeypatch):
    class Refused:
        def __init__(self, **_):
            pass

        def auth_check(self):
            raise RuntimeError("401 Invalid credentials. Confirm that you've configured the correct host.")

    monkeypatch.setattr("langfuse.Langfuse", Refused)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://us.cloud.langfuse.com")
    get_settings.cache_clear()
    lf.reset_tracing()
    assert get_settings().langfuse_host == "https://us.cloud.langfuse.com"  # LANGFUSE_BASE_URL is accepted
    assert lf.tracing_mode() == "local"
    assert "us.cloud.langfuse.com" in (lf.tracing_error() or "") and "401" in (lf.tracing_error() or "")
