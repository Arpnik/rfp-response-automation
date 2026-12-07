from sqlmodel import Session, select

from ai_workflows.llm.client import load_prompt, set_llm_factory, structured_call
from ai_workflows.tests.fakes import FakeLLM, decision
from models.db.tables import AgentStepRow
from models.llm.outputs import EmailTriage


def _steps(engine):
    with Session(engine) as s:
        return s.exec(select(AgentStepRow)).all()


def call(threshold=0.85):
    return structured_call(
        "email_triage",
        EmailTriage,
        {
            "message_id": "<m1>",
            "from_header": "a@b.c",
            "subject": "s",
            "attachments": "none",
            "body": "Please quote JFK to CDG",
        },
        node="triage_email",
        action="llm_triage",
        source_ref="email:<m1>",
        threshold=threshold,
    )


def test_every_prompt_loads():
    for name in [
        "email_triage",
        "column_mapping",
        "requirement_extraction",
        "pricing_reply",
        "quote_draft",
        "shipper_reply",
        "contact_extraction",
        "clarification_draft",
        "answer_draft",
    ]:
        p = load_prompt(name)
        assert p.version.startswith("v") and p.system and "{{" in p.user


def test_accepted_above_threshold_and_audited(sqlite_db):
    ev = [{"source_id": "<m1>", "quote": "Please quote JFK to CDG"}]
    fake = FakeLLM(lambda s, u: decision(0.9, "asks for a quote", ev, label="rfp_candidate"))
    set_llm_factory(lambda: fake)
    r = call()
    assert r.accepted and r.output.label == "rfp_candidate" and r.attempts == 1
    assert "Please quote JFK to CDG" in fake.calls[0]["user"]
    assert fake.calls[0]["kwargs"]["output_config"]["format"]["type"] == "json_schema"
    (step,) = _steps(sqlite_db)
    assert step.model and step.model_params["effort"] and step.prompt_version == "email_triage@v2"
    assert step.evidence[0]["quote"] == "Please quote JFK to CDG" and step.threshold == 0.85
    assert step.source_ref and step.reasoning


def test_threshold_boundary():
    set_llm_factory(lambda: FakeLLM(lambda s, u: decision(0.85, label="other")))
    assert call().accepted  # at the threshold: used
    set_llm_factory(lambda: FakeLLM(lambda s, u: decision(0.8499, label="other")))
    r = call()
    assert r.output is not None and not r.accepted and r.needs_human


def test_retry_with_validation_error_then_success():
    answers = iter(["not json", decision(0.9, label="other")])
    fake = FakeLLM(lambda s, u: next(answers))
    set_llm_factory(lambda: fake)
    r = call()
    assert r.accepted and r.attempts == 2
    assert "did not validate" in fake.calls[1]["user"]


def test_failure_goes_to_human(sqlite_db):
    set_llm_factory(lambda: FakeLLM(lambda s, u: "still not json"))
    r = call()
    assert r.output is None and r.needs_human and r.error
    assert _steps(sqlite_db)[0].status == "error"


def test_refusal_goes_to_human():
    set_llm_factory(lambda: FakeLLM(lambda s, u: "", stop_reason="refusal"))
    r = call()
    assert r.output is None and "declined" in r.error
