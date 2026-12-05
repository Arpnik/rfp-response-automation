"""End to end through the LangGraph graph with fakes for the LLM and the mailbox (design §16)."""

import io
from pathlib import Path

import pandas as pd
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlmodel import Session, select

from ai_workflows.graphs.decisions import decide
from ai_workflows.graphs.runner import WorkflowRunner
from ai_workflows.integrations.email import outbox
from ai_workflows.integrations.email.inbox import process_inbound
from ai_workflows.llm.client import set_llm_factory
from ai_workflows.tests.conftest import APP, PRICING
from ai_workflows.tests.fakes import FakeLLM, FakeSender, smart_responder
from ai_workflows.tools.imports.service import create_import, load_transit_table
from models.db.tables import (
    AgentStepRow,
    Checkpoint,
    KickoffMeeting,
    Lane,
    Proposal,
    ProposalLane,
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
        assert len(s.exec(select(ProposalLane)).all()) == len(priced_refs)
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
