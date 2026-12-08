"""End to end through the LangGraph graph with fakes for the LLM and the mailbox (design §16)."""

import io
from pathlib import Path

import pandas as pd
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlmodel import Session, col, select

from ai_workflows.graphs.decisions import decide
from ai_workflows.graphs.runner import WorkflowRunner
from ai_workflows.integrations.email import outbox
from ai_workflows.integrations.email.inbox import process_inbound
from ai_workflows.llm.client import set_llm_factory
from ai_workflows.tests.conftest import APP, PRICING
from ai_workflows.tests.fakes import FakeLLM, FakeSender, _json_after, decision, smart_responder
from ai_workflows.tools.imports.service import create_import, load_transit_table
from models.db.tables import (
    AgentStepRow,
    Checkpoint,
    ImportJob,
    KickoffMeeting,
    Lane,
    Proposal,
    ProposalLane,
    ReviewItem,
    Rfp,
    Shipper,
)
from models.domain.email import AttachmentData, InboundEmail
from models.domain.enums import CheckpointStatus, ImportDataset, ImportSource, LaneStatus, RfpStatus

DATA = Path(__file__).resolve().parents[2] / "data" / "Air_Freight_RFP_Mock_Data.xlsx"
SHIPPER = "maya@acme-shipping.test"


def rfp_xlsx(rows: slice) -> bytes:
    df = pd.read_excel(DATA, sheet_name="Shipper RFP").iloc[rows]
    buf = io.BytesIO()
    df.to_excel(buf, index=False, sheet_name="Shipper RFP")
    return buf.getvalue()


def inbound(sender, subject, body, mid, attachments=(), in_reply_to=None):
    return InboundEmail(
        message_id=mid,
        from_address=sender,
        from_name="Maya",
        subject=subject,
        body_text=body,
        attachments=list(attachments),
        in_reply_to=in_reply_to,
        spf="pass",
        dkim="pass",
        dmarc="pass",
    )


def pending(engine, rfp_id, cp_type):
    with Session(engine) as s:
        return s.exec(
            select(Checkpoint).where(
                Checkpoint.rfp_id == rfp_id, Checkpoint.type == cp_type, Checkpoint.status == CheckpointStatus.PENDING
            )
        ).first()


@pytest.fixture
def world(sqlite_db):
    set_llm_factory(lambda: FakeLLM(smart_responder))
    sender = FakeSender(APP)
    outbox.set_sender_factory(lambda: sender)
    job = create_import(
        DATA.read_bytes(), DATA.name, ImportDataset.TRANSIT_TABLE, ImportSource.TRANSIT_TABLE, sheet="Transit Table"
    )
    assert load_transit_table(job.id) == 100
    return WorkflowRunner(InMemorySaver()), sender, sqlite_db


def test_full_flow_accept(world):
    runner, sender, engine = world
    # Lanes 1-3: FAI→SIN (disconnected, infeasible), MEX→CDG (DG), DFW→MEX (HVS)
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(0, 3)))
    process_inbound(inbound(SHIPPER, "Request for quote", "Please see attached lanes.", "<rfp1@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
        assert rfp.status == RfpStatus.PENDING_REVIEW
        assert len(s.exec(select(Lane)).all()) == 3

    # New sender review: nothing proceeds until a human approves.
    cp = pending(engine, rfp.id, "shipper_review")
    assert cp.payload["name"] == "Maya" and cp.payload["warnings"] == []
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")

    # Infeasible lane(s) go to lane override; decline them.
    cp = pending(engine, rfp.id, "lane_override")
    assert cp is not None and any(x["origin"] == "FAI" for x in cp.payload["lanes"])
    decide(
        runner,
        cp.id,
        CheckpointStatus.APPROVED,
        {"lanes": {str(x["lane_id"]): {"action": "decline"} for x in cp.payload["lanes"]}},
        "alex",
    )

    # CHECKPOINT 1, then exactly one pricing email for the RFP (user decision).
    cp = pending(engine, rfp.id, "route_plan_approval")
    assert not sender.sent, "nothing is sent before Checkpoint 1 (D7)"
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")
    assert len(sender.sent) == 1 and sender.sent[0].to == PRICING
    req = sender.sent[0]
    assert f"[{rfp.rfp_ref}]" in req.subject and req.reference_headers["X-RFP-Ref"] == rfp.rfp_ref
    assert req.attachments[0].file_name.endswith(".csv")

    with Session(engine) as s:
        priced_refs = [ln.lane_ref for ln in s.exec(select(Lane)).all() if ln.status == LaneStatus.ROUTED]
    assert priced_refs

    # Partial pricing reply: one lane now, the rest later; latest price wins.
    first, rest = priced_refs[0], priced_refs[1:]
    process_inbound(
        inbound(PRICING, f"Re: [{rfp.rfp_ref}] Pricing request", f"{first}: 1000 USD per ton", "<p1@pricing>"), runner
    )
    with Session(engine) as s:
        assert s.get(Rfp, rfp.id).status == RfpStatus.AWAITING_PRICING
    body = "\n".join(f"{r}: 1500 USD per ton" for r in [first, *rest])
    process_inbound(inbound(PRICING, f"Re: [{rfp.rfp_ref}] Pricing request", body, "<p2@pricing>"), runner)

    # CHECKPOINT 2, then the quote goes to the approved shipper address only.
    cp = pending(engine, rfp.id, "quote_approval")
    assert cp is not None
    assert all(x["price_per_ton"] == 1500 for x in cp.payload["lanes"] if x["quoted"])
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")
    quote = sender.sent[-1]
    with Session(engine) as s:
        prop = s.exec(select(Proposal)).one()
    assert quote.to == SHIPPER and f"[{prop.proposal_ref}]" in quote.subject and prop.sent_at is not None

    # A marketing sender quoting the proposal reference is not linked (D10).
    process_inbound(
        inbound("promo@deals.test", f"About {prop.proposal_ref}", "We accept your rates!", "<m1@x>"), runner
    )
    with Session(engine) as s:
        assert s.exec(select(Proposal)).one().status == "sent"

    # Shipper accepts with a reason -> one-transaction persist, then kickoff approval before the invite.
    process_inbound(
        inbound(SHIPPER, f"Re: [{prop.proposal_ref}] Proposal", "We ACCEPT because the routing is fast.", "<a1@acme>"),
        runner,
    )
    with Session(engine) as s:
        prop = s.exec(select(Proposal)).one()
        assert prop.status == "accepted" and prop.reason == "the routing is fast"
        rows = s.exec(select(ProposalLane)).all()
        assert len([r for r in rows if r.decline_reason is None]) == len(priced_refs)
        # Declined lanes are stored too, with their reason, so the record matches the email.
        declined = [r for r in rows if r.decline_reason]
        assert declined and len(rows) == len(s.exec(select(Lane)).all())
        assert all(r.route_id is None and r.price_per_ton is None for r in declined)
        meeting = s.exec(select(KickoffMeeting)).one()
        assert meeting.scheduled_for.hour == 10
    n_before = len(sender.sent)
    cp = pending(engine, rfp.id, "kickoff_approval")
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")
    assert len(sender.sent) == n_before + 1 and sender.sent[-1].attachments[0].file_name.endswith(".ics")
    assert runner.status(rfp.rfp_ref)["finished"]

    # Every audit row has a source and a reasoning (§16); LLM rows record model and params.
    with Session(engine) as s:
        steps = s.exec(select(AgentStepRow)).all()
    assert steps and all(st.source_ref and st.reasoning for st in steps)
    assert all(st.model_params for st in steps if st.model)


def test_reject_without_reason_and_clarification(world):
    runner, sender, engine = world
    # Pre-approved shipper: no review needed.
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 2)))  # MEX→CDG only
    process_inbound(inbound(SHIPPER, "RFP", "lanes attached", "<r2@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    assert pending(engine, rfp.id, "shipper_review") is None
    cp = pending(engine, rfp.id, "route_plan_approval")
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")
    lane_ref = f"{rfp.rfp_ref}-L01"
    process_inbound(inbound(PRICING, f"Re: [{rfp.rfp_ref}]", f"{lane_ref}: 2100 USD/t", "<p@x>"), runner)
    cp = pending(engine, rfp.id, "quote_approval")
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")
    with Session(engine) as s:
        prop = s.exec(select(Proposal)).one()

    # Reply with no reference: linked to the one open proposal, then a clarification needs approval.
    process_inbound(inbound(SHIPPER, "decision", "hmm, maybe", "<c1@acme>"), runner)
    cp = pending(engine, rfp.id, "clarification_approval")
    assert cp is not None and "missing" in cp.payload["problem"]
    sent_before = len(sender.sent)
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")
    assert len(sender.sent) == sent_before + 1

    # Reject with no reason: stored as null, no clarification.
    process_inbound(inbound(SHIPPER, f"Re: [{prop.proposal_ref}]", "We reject.", "<c2@acme>"), runner)
    with Session(engine) as s:
        prop = s.exec(select(Proposal)).one()
        assert prop.status == "rejected" and prop.reason is None
    assert pending(engine, rfp.id, "clarification_approval") is None
    assert runner.status(rfp.rfp_ref)["finished"]


def test_no_transit_table_waits_for_upload(sqlite_db):
    set_llm_factory(lambda: FakeLLM(smart_responder))
    outbox.set_sender_factory(lambda: FakeSender(APP))
    runner = WorkflowRunner(InMemorySaver())
    with Session(sqlite_db) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 2)))
    process_inbound(inbound(SHIPPER, "RFP", "x", "<r3@acme>", [att]), runner)
    with Session(sqlite_db) as s:
        rfp = s.exec(select(Rfp)).one()
    cp = pending(sqlite_db, rfp.id, "transit_table_required")
    assert cp is not None
    job = create_import(
        DATA.read_bytes(), DATA.name, ImportDataset.TRANSIT_TABLE, ImportSource.TRANSIT_TABLE, sheet="Transit Table"
    )
    load_transit_table(job.id)
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"uploaded_import_id": job.id}, "system")
    assert pending(sqlite_db, rfp.id, "route_plan_approval") is not None


def _auto_mode(on: bool) -> None:
    from ai_workflows.persistence.db import session_scope
    from ai_workflows.persistence.repo import set_setting
    from models.config.user_settings import AUTO_APPROVE_ROUTE_PLAN_KEY

    with session_scope() as s:
        set_setting(s, AUTO_APPROVE_ROUTE_PLAN_KEY, "true" if on else "false", "alex")


def test_auto_mode_skips_route_plan_when_every_lane_is_clean(world):
    from backend.app.services.rfp_emails import rfp_emails

    runner, sender, engine = world
    _auto_mode(True)
    # Lanes 2-3 only: MEX→CDG (DG) and DFW→MEX (HVS) both route cleanly.
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 3)))
    process_inbound(inbound(SHIPPER, "Request for quote", "Lanes attached.", "<rfp-auto@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    # A new shipper still needs a person (auto mode covers the route plan only).
    cp = pending(engine, rfp.id, "shipper_review")
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")

    assert pending(engine, rfp.id, "route_plan_approval") is None
    assert len(sender.sent) == 1 and sender.sent[0].to == PRICING
    with Session(engine) as s:
        steps = s.exec(select(AgentStepRow).where(AgentStepRow.action == "auto_approve")).all()
        assert len(steps) == 1 and steps[0].node == "route_plan_approval"

        # The RFP's emails: the original RFP (whole RFP) and the pricing request (names both lanes).
        lanes = [ln.lane_ref for ln in s.exec(select(Lane)).all()]
        emails = rfp_emails(s, s.get(Rfp, rfp.id), lanes[0]).emails
        assert [e.kind for e in emails] == ["rfp", "pricing_request"]
        assert emails[0].lane_refs == [] and emails[1].lane_refs == sorted(lanes)


def test_auto_mode_still_stops_when_a_lane_is_not_clean(world):
    runner, sender, engine = world
    _auto_mode(True)
    # Lane 1 (FAI→SIN) has no route: it goes to lane override, and the plan then waits for a person.
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(0, 3)))
    process_inbound(inbound(SHIPPER, "Request for quote", "Lanes attached.", "<rfp-auto2@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    cp = pending(engine, rfp.id, "shipper_review")
    decide(runner, cp.id, CheckpointStatus.APPROVED, {"action": "approve"}, "alex")
    cp = pending(engine, rfp.id, "lane_override")
    decide(
        runner,
        cp.id,
        CheckpointStatus.APPROVED,
        {"lanes": {str(x["lane_id"]): {"action": "decline"} for x in cp.payload["lanes"]}},
        "alex",
    )
    assert pending(engine, rfp.id, "route_plan_approval") is not None
    assert not sender.sent


def test_zero_or_negative_prices_are_never_usable(world):
    from ai_workflows.nodes._pricing import price_problem, pricing_status
    from ai_workflows.nodes.parse_pricing_replies import save_price
    from backend.app.services.checkpoints import manual_price_problems

    assert price_problem(1240) is None and price_problem("2800.5") is None
    for bad in (0, -5, "0", "abc", float("nan"), None):
        assert price_problem(bad)

    runner, _sender, engine = world
    _auto_mode(True)
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 3)))
    process_inbound(inbound(SHIPPER, "Request for quote", "Lanes attached.", "<rfp-px@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(runner, pending(engine, rfp.id, "shipper_review").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a")
    with Session(engine) as s:
        lanes = s.exec(select(Lane).where(Lane.rfp_id == rfp.id)).all()

    # From the pricing team: stored for the audit trail, but flagged unclear so a person must fix it.
    save_price(
        lanes[0].id,
        price=0,
        currency="USD",
        unclear=False,
        reason=None,
        raw_text="0 USD",
        method="llm",
        confidence=0.99,
        email_id=None,
    )
    save_price(
        lanes[1].id,
        price=-100,
        currency="USD",
        unclear=False,
        reason=None,
        raw_text="-100",
        method="table",
        confidence=None,
        email_id=None,
    )
    with Session(engine) as s:
        priced, _missing, unclear = pricing_status(s, rfp.id)
        assert not priced and {ln.id for ln in unclear} == {lanes[0].id, lanes[1].id}

        # From a person at pricing review or quote approval: refused before it is recorded.
        assert manual_price_problems(s, "pricing_review", {"prices": {str(lanes[0].id): {"price_per_ton": 0}}})
        problems = manual_price_problems(s, "quote_approval", {"prices": {str(lanes[1].id): -3}})
        assert problems and lanes[1].lane_ref in problems[0]
        assert not manual_price_problems(s, "quote_approval", {"prices": {str(lanes[1].id): 1500}})


def test_describe_end_says_who_ended_the_run_and_why():
    from datetime import UTC, datetime

    from backend.app.services.progress import describe_end
    from models.db.tables import AgentStepRow as Step
    from models.db.tables import Checkpoint as Cp
    from models.db.tables import Proposal as Prop

    when = datetime(2026, 12, 6, 12, tzinfo=UTC)
    accepted = Prop(rfp_id=1, proposal_ref="PRP-AAAA", status="accepted", reason="Transit times fit", decided_at=when)
    e = describe_end("accepted", accepted, "Maya Chen", [], None)
    assert (e.verdict, e.label, e.reason) == ("approved", "Accepted by Maya Chen", "Transit times fit")

    rejected = Prop(rfp_id=1, proposal_ref="PRP-BBBB", status="rejected", reason=None)
    e = describe_end("rejected", rejected, "Maya Chen", [], None)
    assert (e.verdict, e.label, e.reason) == ("rejected", "Rejected by Maya Chen", "No reason given.")

    cp = Cp(
        id=7,
        rfp_id=1,
        type="quote_approval",
        status="rejected",
        decided_by="alex",
        decided_at=when,
        notes="Rates too high",
        created_at=when,
    )
    e = describe_end("quote_rejected", None, "Maya Chen", [cp], None)
    assert e.verdict == "rejected" and e.label == "Rejected by alex"
    assert e.title == "Rejected by alex at Quote approval" and e.reason == "Rates too high"

    step = Step(node="plan_routes", action="x", actor="agent", status="done", reasoning="All lanes declined.")
    e = describe_end("no_routable_lanes", None, "Maya Chen", [], step)
    assert e.verdict == "closed" and e.label == "Closed by the agent" and "No lane could be routed" in e.reason


def test_progress_reports_how_a_closed_rfp_ended(world):
    from backend.app.services import runtime
    from backend.app.services.progress import rfp_progress

    runner, _sender, engine = world
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 3)))
    process_inbound(inbound(SHIPPER, "Request for quote", "Lanes attached.", "<rfp-end@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(runner, pending(engine, rfp.id, "shipper_review").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a")
    cp = pending(engine, rfp.id, "route_plan_approval")
    decide(runner, cp.id, CheckpointStatus.REJECTED, {"action": "reject"}, "alex", "Customer withdrew the tender")

    runtime.set_runner(runner)  # the progress service reads the graph status from the app's runner
    try:
        with Session(engine) as s:
            p = rfp_progress(s, s.get(Rfp, rfp.id))
    finally:
        runtime.set_runner(None)
    assert p.finished and p.end is not None
    assert p.end.verdict == "rejected" and p.end.label == "Rejected by alex"
    assert p.end.title == "Rejected by alex at Route plan approval"
    assert p.end.reason == "Customer withdrew the tender"
    assert any(e.source == "route_plan_approval" and e.target == "__end__" and e.taken for e in p.edges)


def test_accept_with_a_loosely_typed_reference_is_accepted(world):
    """Regression: subject "Response for PRP - 3DP4" (spaces around the dash) was read as 'no reference'."""
    runner, _sender, engine = world
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 2)))
    process_inbound(inbound(SHIPPER, "RFP", "lanes attached", "<r3@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(
        runner, pending(engine, rfp.id, "route_plan_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a"
    )
    process_inbound(inbound(PRICING, f"Re: [{rfp.rfp_ref}]", f"{rfp.rfp_ref}-L01: 2100 USD/t", "<p3@x>"), runner)
    decide(runner, pending(engine, rfp.id, "quote_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a")
    with Session(engine) as s:
        prop = s.exec(select(Proposal)).one()
    loose = prop.proposal_ref.replace("-", " - ")  # "PRP - 3DP4"
    body = (
        "Hi RFP Team,\nThanks for reaching out so quickly.\nWe accept the proposal for both lanes. "
        "Could we hold the kickoff call on\nThursday at 15:00 UTC?\n\nRegards,\nShippers' Team"
    )
    process_inbound(inbound(SHIPPER, f"Response for {loose}", body, "<loose@acme>"), runner)
    with Session(engine) as s:
        assert s.exec(select(Proposal)).one().status == "accepted"
    assert pending(engine, rfp.id, "clarification_approval") is None
    assert pending(engine, rfp.id, "kickoff_approval") is not None


def test_shipper_reply_prompt_gets_today_and_the_proposal():
    from ai_workflows.llm.client import load_prompt

    system, user = load_prompt("shipper_reply").render(
        today="Sunday 2026-12-06",
        proposal_ref="PRP-3DP4",
        proposal_sent_at="2026-12-06T11:01:00+00:00",
        proposal_subject="[PRP-3DP4] Proposal",
        proposal_lanes=[{"lane_reference": "RFP-YKXM-L02", "quoted": True}],
        message_id="<m>",
        from_header="a <a@b>",
        subject="Response for PRP - 3DP4",
        body="We accept.",
    )
    assert "{{" not in system + user  # every placeholder filled, in both sections
    assert "Today is Sunday 2026-12-06" in system
    assert "Reference: PRP-3DP4" in user and "RFP-YKXM-L02" in user


def test_reprocess_reads_a_reply_again_with_guards(world, monkeypatch):
    """The real story: a loosely typed reference was missed, then fixed; the same email is read again."""
    import ai_workflows.nodes.classify_shipper_reply as csr
    from ai_workflows.integrations.email.inbox import ReprocessRefused, reprocess_blocker, reprocess_email

    runner, _sender, engine = world
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 2)))
    rfp_email = process_inbound(inbound(SHIPPER, "RFP", "lanes attached", "<r4@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(
        runner, pending(engine, rfp.id, "route_plan_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a"
    )
    process_inbound(inbound(PRICING, f"Re: [{rfp.rfp_ref}]", f"{rfp.rfp_ref}-L01: 2100 USD/t", "<p4@x>"), runner)
    decide(runner, pending(engine, rfp.id, "quote_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a")
    with Session(engine) as s:
        prop = s.exec(select(Proposal)).one()

    # The old behaviour: "PRP - XXXX" not recognised -> clarification.
    monkeypatch.setattr(csr, "mentions_reference", lambda *_a: False)
    subject = f"Response for {prop.proposal_ref.replace('-', ' - ')}"
    reply = process_inbound(inbound(SHIPPER, subject, "We accept the proposal for both lanes.", "<rp@acme>"), runner)
    cp = pending(engine, rfp.id, "clarification_approval")
    assert cp is not None

    # Still held at the checkpoint: refused, or skipping it would mark it handled again and lose the re-read.
    with pytest.raises(ReprocessRefused, match="checkpoint"):
        reprocess_email(reply, "alex", runner)
    decide(runner, cp.id, CheckpointStatus.SKIPPED, {"action": "skip"}, "alex")
    assert reprocess_blocker(reply, runner) is None  # the button is enabled again

    # Fixed; read the same email again -> accepted, no clarification.
    monkeypatch.undo()
    rfp_ref, label, runs_now = reprocess_email(reply, "alex", runner)
    assert (rfp_ref, label, runs_now) == (rfp.rfp_ref, "shipper_reply", True)
    runner.resume_if_waiting(rfp_ref, label)
    with Session(engine) as s:
        assert s.exec(select(Proposal)).one().status == "accepted"
        assert s.exec(select(AgentStepRow).where(AgentStepRow.action == "human_reprocess")).first() is not None
    assert pending(engine, rfp.id, "kickoff_approval") is not None

    # Decided now: reading it again could store the acceptance twice. The UI greys the button with this reason.
    assert "accepted" in (reprocess_blocker(reply, runner) or "")
    with pytest.raises(ReprocessRefused, match="accepted"):
        reprocess_email(reply, "alex", runner)
    # A new-RFP email would start a second RFP.
    with pytest.raises(ReprocessRefused, match="Only pricing and shipper replies"):
        reprocess_email(rfp_email, "alex", runner)


def test_requirements_come_from_an_attached_request_file(world):
    """The brief's 'unstructured text file': a lane table without a requirements column, plus the shipper's
    written request as a .txt attachment."""
    import io as _io

    from openpyxl import Workbook

    runner, _sender, engine = world
    wb = Workbook()
    ws = wb.active
    ws.append(["Origin (airport)", "Destination (airport)", "Tons of freight", "Maximum transit time (days)"])
    ws.append(["MEX", "CDG", 12.3, 11])
    ws.append(["DFW", "MEX", 36.2, 17])
    buf = _io.BytesIO()
    wb.save(buf)
    request = b"MEX to CDG: please arrange dangerous-goods handling on every leg."
    atts = [
        AttachmentData(file_name="lanes.xlsx", content=buf.getvalue()),
        AttachmentData(file_name="request.txt", content=request),
    ]
    process_inbound(inbound(SHIPPER, "RFP", "Lanes attached, requirements in the note.", "<txt@acme>", atts), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(runner, pending(engine, rfp.id, "shipper_review").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a")
    with Session(engine) as s:
        lanes = s.exec(select(Lane).order_by(col(Lane.seq))).all()
    assert len(lanes) == 2
    # Claude merges what the note says about MEX to CDG into that table lane.
    assert "dangerous-goods" in (lanes[0].raw_requirements_text or "")
    assert "DANGEROUS_GOODS" in lanes[0].parsed_requirements  # read from the attached file


def test_pricing_reply_naming_only_the_rfp_with_a_price_sheet(world):
    """Regression: '[RFP-XXXX]' in the subject and prices in an attached CSV was held as 'unknown reference',
    because the RFP code was only registered once the proposal existed."""
    runner, _sender, engine = world
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 2)))
    process_inbound(inbound(SHIPPER, "RFP", "lanes attached", "<r9@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(
        runner, pending(engine, rfp.id, "route_plan_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a"
    )
    sheet = AttachmentData(
        file_name="prices.csv", content=f"lane_reference,price_per_ton,currency\n{rfp.rfp_ref}-L01,2100,USD\n".encode()
    )
    process_inbound(
        inbound(PRICING, f"Re: [{rfp.rfp_ref}] Pricing request", "Rates attached.", "<ps@x>", [sheet]), runner
    )
    with Session(engine) as s:
        assert s.exec(select(ReviewItem)).first() is None  # not held for review
    assert pending(engine, rfp.id, "quote_approval") is not None  # priced from the sheet; quote drafted


def test_rfp_and_prices_as_tables_in_word_documents(world, tmp_path):
    """Lanes as a table in a .docx RFP, and prices as a table in a .docx pricing reply."""
    from docx import Document

    def docx(rows):
        d = Document()
        d.add_paragraph("See the table below.")
        t = d.add_table(rows=len(rows), cols=len(rows[0]))
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                t.cell(r, c).text = str(v)
        p = tmp_path / f"t{len(rows)}{len(rows[0])}.docx"
        d.save(p)
        return p.read_bytes()

    runner, _sender, engine = world
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    rfp_doc = docx(
        [
            ["Origin", "Destination", "Tons", "Max transit (days)", "Special requirements"],
            ["MEX", "CDG", "12.3", "11", "please arrange dangerous-goods handling on every leg"],
        ]
    )
    process_inbound(
        inbound(
            SHIPPER,
            "RFP",
            "Lanes in the attached document.",
            "<d1@acme>",
            [AttachmentData(file_name="rfp.docx", content=rfp_doc)],
        ),
        runner,
    )
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
        lane = s.exec(select(Lane)).one()
    assert (lane.origin, lane.destination, lane.tons, lane.max_transit_days) == ("MEX", "CDG", 12.3, 11)
    decide(
        runner, pending(engine, rfp.id, "route_plan_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a"
    )
    price_doc = docx([["Lane reference", "Price per ton", "Currency"], [f"{rfp.rfp_ref}-L01", "2100", "USD"]])
    process_inbound(
        inbound(
            PRICING,
            f"Re: [{rfp.rfp_ref}] Pricing request",
            "Rates attached.",
            "<d2@x>",
            [AttachmentData(file_name="prices.docx", content=price_doc)],
        ),
        runner,
    )
    with Session(engine) as s:
        assert s.exec(select(Lane)).one().status == LaneStatus.PRICED
    assert pending(engine, rfp.id, "quote_approval") is not None


def test_prices_in_an_attached_letter_and_an_unreadable_reply(world):
    """Prices written in an attached .txt letter are read with the body; a reply Claude can't read goes to a person."""
    runner, _sender, engine = world
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    csv = b"origin,destination,tons,max_transit_days,requirements\nMEX,CDG,12.3,11,none\nDFW,MEX,36.2,17,none\n"
    process_inbound(
        inbound(SHIPPER, "RFP", "Lanes attached.", "<p1@acme>", [AttachmentData(file_name="l.csv", content=csv)]),
        runner,
    )
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(
        runner, pending(engine, rfp.id, "route_plan_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a"
    )
    letter = f"Dear team,\n{rfp.rfp_ref}-L01 MEX-CDG: 2100 USD per ton.\n".encode()
    process_inbound(
        inbound(
            PRICING,
            f"Re: [{rfp.rfp_ref}] Pricing",
            "Our rates are in the letter.",
            "<p2@x>",
            [AttachmentData(file_name="rates.txt", content=letter)],
        ),
        runner,
    )
    with Session(engine) as s:
        lanes = {ln.seq: ln for ln in s.exec(select(Lane)).all()}
    assert lanes[1].status == LaneStatus.PRICED and lanes[2].status != LaneStatus.PRICED

    process_inbound(inbound(PRICING, f"Re: [{rfp.rfp_ref}] Pricing", "unreadable #### 9?0 /t", "<p3@x>"), runner)
    cp = pending(engine, rfp.id, "pricing_review")
    assert cp is not None
    (lane,) = cp.payload["lanes"]  # L01 keeps its price; only the unpriced lane needs a person
    assert lane["state"] == "unclear" and "couldn't read the prices" in lane["reason"]
    email = cp.payload["emails"][str(lane["email_id"])]  # the reviewer sees the reply itself
    assert "unreadable" in email["body_text"] and lane["raw_text"] is None


def test_a_lane_with_a_blank_requirements_cell_is_read_from_the_email(world):
    """One blank cell in the requirements column: that lane is read from the whole request, not left empty."""
    runner, _sender, engine = world
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    csv = (
        b"origin,destination,tons,max_transit_days,requirements\n"
        b"MEX,CDG,12.3,11,dangerous goods on every leg\nDFW,MEX,36.2,17,\n"
    )
    body = "Lanes attached. Standard general cargo is fine for DFW to MEX, no special services needed."
    process_inbound(
        inbound(SHIPPER, "RFP", body, "<b1@acme>", [AttachmentData(file_name="l.csv", content=csv)]), runner
    )
    with Session(engine) as s:
        lanes = {ln.seq: ln for ln in s.exec(select(Lane)).all()}
    assert lanes[2].parsed_requirements == ["STANDARD_GENERAL_CARGO"]
    assert lanes[1].parsed_requirements == ["DANGEROUS_GOODS"]  # a lane with its own note still uses it


def _rfp_with_one_hedged_lane(runner, engine, auto: bool, tag: str):
    """An RFP whose single lane is confidently read but has a hedged service (required + possible)."""
    from ai_workflows.persistence.repo import set_setting
    from models.config.user_settings import AUTO_APPROVE_ROUTE_PLAN_KEY
    from models.db.tables import ShipperAddress

    def responder(system, user):
        if "special services the shipper requires" in system:
            ref = _json_after(user, "Lanes (JSON")[0]["lane_reference"]
            return {
                "lanes": [
                    decision(
                        0.9,
                        "careful handling is clear; temperature control is only preferred",
                        lane_reference=ref,
                        required_services=["FRAGILE_HANDLING"],
                        possible_services=["TEMPERATURE_CONTROLLED_2_8C"],
                        notes=None,
                        ambiguous_phrases=["temperature-controlled handling is preferred where possible"],
                    )
                ]
            }
        return smart_responder(system, user)

    set_llm_factory(lambda: FakeLLM(responder))
    with Session(engine) as s:
        set_setting(s, AUTO_APPROVE_ROUTE_PLAN_KEY, "true" if auto else "false", "test")
        if not s.exec(select(Shipper)).first():
            sh = Shipper(name="Acme", status="active")
            s.add(sh)
            s.flush()
            s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    note = "Temperature-controlled handling is preferred where possible, with careful handling throughout transit."
    csv = f'origin,destination,tons,max_transit_days,requirements\nDXB,MIA,38.8,9,"{note}"\n'.encode()
    att = AttachmentData(file_name="l.csv", content=csv)
    process_inbound(inbound(SHIPPER, "RFP", "Lanes attached.", f"<{tag}@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp).order_by(col(Rfp.id).desc())).first()
        lane = s.exec(select(Lane).where(Lane.rfp_id == rfp.id)).one()
    return rfp, lane


def test_auto_mode_takes_required_and_possible_services_when_confident(world):
    runner, _sender, engine = world
    rfp, lane = _rfp_with_one_hedged_lane(runner, engine, auto=True, tag="a1")
    assert set(lane.parsed_requirements) == {"FRAGILE_HANDLING", "TEMPERATURE_CONTROLLED_2_8C"}
    assert lane.requirements_method == "llm_auto"
    assert pending(engine, rfp.id, "requirement_confirmation") is None  # no wait for a person

    rfp, lane = _rfp_with_one_hedged_lane(runner, engine, auto=False, tag="a2")  # auto mode off: a person confirms
    cp = pending(engine, rfp.id, "requirement_confirmation")
    assert cp is not None
    assert set(cp.payload["lanes"][0]["proposed_services"]) == {"FRAGILE_HANDLING", "TEMPERATURE_CONTROLLED_2_8C"}


def test_pricing_reply_prompt_has_the_full_lane_table_and_is_traced(world, monkeypatch):
    """Claude reads a pricing reply with the complete lane table (route, tons, services, days, price state)
    and the whole reply; the exact prompt is what goes to the trace (Langfuse, or the local trace log)."""
    import json

    from ai_workflows.llm import client as llm_client

    runner, _sender, engine = world
    fake = FakeLLM(smart_responder)
    set_llm_factory(lambda: fake)
    traced = []
    monkeypatch.setattr(llm_client, "emit_generation", lambda name, **kw: traced.append((name, kw)))

    att = AttachmentData(file_name="rfp.xlsx", content=rfp_xlsx(slice(1, 3)))  # MEX→CDG, DFW→MEX: both feasible
    process_inbound(inbound(SHIPPER, "Request for quote", "Please see attached lanes.", "<rfp9@acme>", [att]), runner)
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(runner, pending(engine, rfp.id, "shipper_review").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a")
    decide(
        runner, pending(engine, rfp.id, "route_plan_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a"
    )
    with Session(engine) as s:
        lanes = sorted(s.exec(select(Lane).where(Lane.rfp_id == rfp.id)).all(), key=lambda ln: ln.seq)

    body = f"{lanes[0].lane_ref}: 2,800 USD per ton (DG included)"
    process_inbound(inbound(PRICING, f"Re: [{rfp.rfp_ref}] Pricing request", body, "<p9@pricing>"), runner)

    call = next(c for c in fake.calls if "extract prices from a reply" in c["system"])
    user = call["user"]
    table = json.loads(user[user.index("[") : user.index("]\n\nReply from the pricing team") + 1])
    assert [r["lane_reference"] for r in table] == [ln.lane_ref for ln in lanes]
    first = table[0]
    assert (first["origin"], first["destination"]) == ("MEX", "CDG") and first["route"].startswith("MEX")
    assert first["tons"] == lanes[0].tons and first["max_transit_days"] == lanes[0].max_transit_days
    assert first["services_required"] == ["Dangerous goods"] and first["price_status"] == "missing"
    assert body in user and "Message-ID: <p9@pricing>" in user

    _name, kw = next(t for t in traced if t[0] == "parse_pricing_replies.llm_extract")
    assert kw["input"] == {"system": call["system"], "user": user}
    assert kw["metadata"]["prompt_version"] == "pricing_reply@v6"
    assert kw["output"]["lanes"][0]["lane_reference"] == lanes[0].lane_ref


def test_pricing_review_can_save_some_lanes_and_wait_for_the_rest(world):
    """A reviewer fixes the unclear lane only: the missing lane stays open and the RFP waits for pricing again."""
    runner, _sender, engine = world
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    csv = (
        b"origin,destination,tons,max_transit_days,requirements\n"
        b"MEX,CDG,12.3,11,none\nDFW,MEX,36.2,17,none\nATL,MEX,5,9,none\n"
    )
    process_inbound(
        inbound(SHIPPER, "RFP", "Lanes attached.", "<s1@acme>", [AttachmentData(file_name="l.csv", content=csv)]),
        runner,
    )
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(
        runner, pending(engine, rfp.id, "route_plan_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a"
    )
    ref = rfp.rfp_ref
    process_inbound(
        inbound(PRICING, f"Re: [{ref}] Pricing", f"{ref}-L01: 2100 USD per ton\n{ref}-L02: 1.9 USD per kg", "<q1@x>"),
        runner,
    )
    cp = pending(engine, rfp.id, "pricing_review")
    assert cp is not None
    states = {ln["lane_ref"]: ln["state"] for ln in cp.payload["lanes"]}
    assert states == {f"{ref}-L02": "unclear", f"{ref}-L03": "missing"}
    l02 = next(ln["lane_id"] for ln in cp.payload["lanes"] if ln["lane_ref"] == f"{ref}-L02")

    # Only L02 is fixed; L03 is left empty.
    decide(
        runner,
        cp.id,
        CheckpointStatus.EDITED,
        {"prices": {str(l02): {"price_per_ton": 1900, "currency": "USD"}}, "decline": []},
        "a",
    )
    assert pending(engine, rfp.id, "pricing_review") is None  # not reopened for the lane left open
    with Session(engine) as s:
        assert s.get(Rfp, rfp.id).status == RfpStatus.AWAITING_PRICING
        lanes = {ln.seq: ln for ln in s.exec(select(Lane)).all()}
        assert lanes[2].status == LaneStatus.PRICED and lanes[3].status != LaneStatus.PRICED

    # The pricing team prices the last lane later: the quote is drafted.
    process_inbound(inbound(PRICING, f"Re: [{ref}] Pricing", f"{ref}-L03: 2300 USD per ton", "<q2@x>"), runner)
    assert pending(engine, rfp.id, "quote_approval") is not None


def test_claude_reads_every_attachment_of_a_pricing_reply(world):
    """A reply with two spreadsheets (CSV and a two-sheet Excel), a PDF letter and an image: Claude gets the body
    and every file's text in one call, with every lane of the RFP (a declined lane is listed as not_priced)."""
    import json

    from ai_workflows.tests.test_brief_gaps import _pdf

    runner, _sender, engine = world
    fake = FakeLLM(smart_responder)
    set_llm_factory(lambda: fake)
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name="Acme", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    csv = (
        b"origin,destination,tons,max_transit_days,requirements\n"
        b"MEX,CDG,12.3,11,none\nDFW,MEX,36.2,17,none\nATL,MEX,5,9,none\nMEX,DFW,8,9,none\n"
    )
    process_inbound(
        inbound(SHIPPER, "RFP", "Lanes attached.", "<m1@acme>", [AttachmentData(file_name="l.csv", content=csv)]),
        runner,
    )
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
        lanes = {ln.seq: ln for ln in s.exec(select(Lane)).all()}
    ref = rfp.rfp_ref
    decide(
        runner,
        pending(engine, rfp.id, "route_plan_approval").id,
        CheckpointStatus.APPROVED,
        {"action": "approve", "decline": [lanes[4].id]},
        "a",
    )

    xlsx = io.BytesIO()
    with pd.ExcelWriter(xlsx) as w:
        pd.DataFrame([[f"{ref}-L02", 1850, "USD"]], columns=["Lane", "Rate/t", "Cur"]).to_excel(
            w, sheet_name="Europe", index=False
        )
        pd.DataFrame([["notes", "valid 30 days"]], columns=["k", "v"]).to_excel(w, sheet_name="Terms", index=False)
    atts = [
        AttachmentData(file_name="rates_a.csv", content=f"lane,price\n{ref}-L01,2100 USD\n".encode()),
        AttachmentData(file_name="rates_b.xlsx", content=xlsx.getvalue()),
        AttachmentData(file_name="letter.pdf", content=_pdf(f"{ref}-L03 rate 2300 USD per ton")),
        AttachmentData(file_name="logo.png", content=b"\x89PNG\r\n"),
    ]
    process_inbound(inbound(PRICING, f"Re: [{ref}] Pricing", "Rates attached.", "<m2@x>", atts), runner)

    calls = [c for c in fake.calls if "extract prices from a reply" in c["system"]]
    assert len(calls) == 1  # one call with everything
    user = calls[0]["user"]
    for marker in (
        "--- Attached file: rates_a.csv ---",
        "--- Attached file: rates_b.xlsx ---",
        "[Sheet: Europe]",
        f"{ref}-L02 | 1850 | USD",
        "[Sheet: Terms]",
        "--- Attached file: letter.pdf ---",
        "--- Attached file: logo.png (could not be read as text) ---",
    ):
        assert marker in user, marker
    table = json.loads(user[user.index("[") : user.index("]\n\nReply from the pricing team") + 1])
    by_ref = {r["lane_reference"]: r for r in table}
    assert len(table) == 4 and by_ref[f"{ref}-L04"]["price_status"] == "not_priced"
    assert "declined" in by_ref[f"{ref}-L04"]["not_priced_reason"]

    with Session(engine) as s:
        lanes = {ln.seq: ln for ln in s.exec(select(Lane)).all()}
        assert [lanes[i].status for i in (1, 2, 3)] == [LaneStatus.PRICED] * 3
        assert lanes[4].status == LaneStatus.DECLINED
        step = s.exec(
            select(AgentStepRow).where(AgentStepRow.node == "parse_pricing_replies", AgentStepRow.action == "apply_llm")
        ).one()
        assert step.output["attachments_unreadable"] == ["logo.png"]
    assert pending(engine, rfp.id, "quote_approval") is not None


def _priced_rfp_waiting(runner, engine, tag):
    with Session(engine) as s:
        from models.db.tables import ShipperAddress

        sh = Shipper(name=f"Acme {tag}", status="active")
        s.add(sh)
        s.flush()
        s.add(ShipperAddress(shipper_id=sh.id, email=SHIPPER, match_source="approved"))
        s.commit()
    csv = b"origin,destination,tons,max_transit_days,requirements\nMEX,CDG,12.3,11,none\nDFW,MEX,36.2,17,none\n"
    process_inbound(
        inbound(SHIPPER, "RFP", "Lanes attached.", f"<{tag}@acme>", [AttachmentData(file_name="l.csv", content=csv)]),
        runner,
    )
    with Session(engine) as s:
        rfp = s.exec(select(Rfp)).one()
    decide(
        runner, pending(engine, rfp.id, "route_plan_approval").id, CheckpointStatus.APPROVED, {"action": "approve"}, "a"
    )
    return rfp


def test_low_confidence_prices_go_to_a_person(world):
    """Prices Claude reads with confidence below the threshold are kept but unclear: pricing review, no quote."""
    runner, _sender, engine = world

    def unsure(system, user):
        out = smart_responder(system, user)
        if "extract prices from a reply" in system:
            out["confidence"] = 0.5
        return out

    set_llm_factory(lambda: FakeLLM(unsure))
    rfp = _priced_rfp_waiting(runner, engine, "lc")
    ref = rfp.rfp_ref
    process_inbound(
        inbound(PRICING, f"Re: [{ref}] Pricing", f"{ref}-L01: 2100 USD per ton\n{ref}-L02: 1900 USD per ton", "<lc@x>"),
        runner,
    )
    cp = pending(engine, rfp.id, "pricing_review")
    assert cp is not None and pending(engine, rfp.id, "quote_approval") is None
    assert {ln["state"] for ln in cp.payload["lanes"]} == {"unclear"}
    assert all("below the threshold" in ln["reason"] for ln in cp.payload["lanes"])
    assert {ln["price_per_ton"] for ln in cp.payload["lanes"]} == {2100, 1900}  # shown to the reviewer


def test_a_failed_pricing_call_goes_to_a_person(world):
    """If Claude gives no valid answer, the open lanes go to pricing review instead of silently waiting."""
    runner, _sender, engine = world

    def broken(system, user):
        return "not json" if "extract prices from a reply" in system else smart_responder(system, user)

    set_llm_factory(lambda: FakeLLM(broken))
    rfp = _priced_rfp_waiting(runner, engine, "fc")
    process_inbound(inbound(PRICING, f"Re: [{rfp.rfp_ref}] Pricing", "Rates: see below", "<fc@x>"), runner)
    cp = pending(engine, rfp.id, "pricing_review")
    assert cp is not None and len(cp.payload["lanes"]) == 2
    assert all("couldn't read this reply" in ln["reason"] for ln in cp.payload["lanes"])


def test_pricing_review_shows_claudes_price_and_the_reply_with_its_attachments(world):
    """An unclear price keeps Claude's figure for the reviewer to check, with the reply and its attachments
    (ids for the same viewer as the Inbox and Emails pages)."""
    runner, _sender, engine = world
    set_llm_factory(lambda: FakeLLM(smart_responder))
    rfp = _priced_rfp_waiting(runner, engine, "pv")
    ref = rfp.rfp_ref
    sheet = f"lane,price\n{ref}-L01,2100 USD per ton\n{ref}-L02,1.9 USD per kg\n".encode()
    process_inbound(
        inbound(
            PRICING,
            f"Re: [{ref}] Pricing",
            "Rates in the sheet.",
            "<pv@x>",
            [AttachmentData(file_name="rates.csv", content=sheet, content_type="text/csv")],
        ),
        runner,
    )
    cp = pending(engine, rfp.id, "pricing_review")
    (lane,) = cp.payload["lanes"]
    assert lane["lane_ref"] == f"{ref}-L02" and lane["state"] == "unclear"
    assert lane["price_per_ton"] == 1.9 and lane["currency"] == "USD"  # prefilled in the review form
    email = cp.payload["emails"][str(lane["email_id"])]
    assert email["subject"] == f"Re: [{ref}] Pricing" and email["body_text"] == "Rates in the sheet."
    (att,) = email["attachments"]
    assert att["file_name"] == "rates.csv" and att["content_type"] == "text/csv" and att["id"]


PROSE_RFP = """Hi RFP Team,

We are looking to obtain pricing proposals for two air freight lanes for Q1 2027.

*Lane 1 - Atlanta (ATL) to Mexico City (MEX):* Approximately 8.5 tons of laboratory-related goods,
ideally within 5 days.

*Lane 2 - Amsterdam (AMS) to Mexico City (MEX):* Around 22 tons of general cargo. A transit time of up to
12 days would be acceptable.

Best regards,
Maya
"""


def test_a_prose_email_with_commas_is_read_by_claude_not_as_a_csv(world):
    """Regression: 'Hi RFP Team,' made the body parse as a two-column CSV and sent prose to column mapping.
    Every shipper email now goes to Claude whole, so prose is never read as a table."""
    runner, _sender, engine = world
    set_llm_factory(lambda: FakeLLM(smart_responder))
    process_inbound(inbound(SHIPPER, "Request for quote", PROSE_RFP, "<prose@acme>"), runner)
    with Session(engine) as s:
        job = s.exec(select(ImportJob).where(ImportJob.dataset == ImportDataset.RFP_LANES)).one()
        assert job.file_name == "email_request.txt"  # the text import, not "email_body.csv"
        assert job.source_text and "Lane 2" in job.source_text
        assert "Hi RFP Team" not in job.mapping  # prose is never offered for column mapping


def test_a_lane_table_typed_in_the_body_is_read_by_claude(world):
    """A table typed into the body goes to Claude with the rest of the email; confident, complete lanes are
    used without a person (even with auto mode off)."""
    runner, _sender, engine = world
    body = "Hi team, please quote:\n\norigin,destination,tons,max_transit_days\nMEX,CDG,12.3,11\nDFW,MEX,36.2,17\n"
    process_inbound(inbound(SHIPPER, "Request for quote", body, "<typed@acme>"), runner)
    with Session(engine) as s:
        job = s.exec(select(ImportJob).where(ImportJob.dataset == ImportDataset.RFP_LANES)).one()
        assert job.file_name == "email_request.txt" and job.status == "mapped"
        assert [(r["origin"], r["destination"]) for r in job.rows] == [("MEX", "CDG"), ("DFW", "MEX")]
