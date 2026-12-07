"""kickoff_and_persist: on acceptance, write the proposal and kickoff in one transaction; then
kickoff_approval (user decision) before the .ics invite is emailed."""

from datetime import datetime
from html import escape
from pathlib import Path

from sqlmodel import select

from ai_workflows.integrations.calendar.kickoff import default_kickoff_time, parse_proposed_time, write_ics
from ai_workflows.integrations.email.outbox import send_app_email
from ai_workflows.integrations.email.templates import table_html
from ai_workflows.nodes._common import mark_processed, resuming, wait_for_human
from ai_workflows.nodes._proposal import shipper_address
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import lanes_for, need, now, one
from models.config.settings import get_settings
from models.db.tables import EmailMessage, KickoffMeeting, Proposal, ProposalLane, Rfp
from models.domain.email import AttachmentData, OutboundEmail
from models.domain.enums import Actor, CheckpointType, LaneStatus, ProposalStatus, RfpStatus, StepStatus
from models.workflow.state import RfpWorkflowState


def kickoff_and_persist(state: RfpWorkflowState) -> dict:
    cls = state.last_classification or {}
    reason = cls.get("reason")
    accepted_at = now()
    proposed = parse_proposed_time(cls.get("proposed_kickoff_time"))
    start = proposed or default_kickoff_time(accepted_at)
    try:
        with session_scope() as s:  # one transaction (§10.4)
            p = one(s, Proposal, state.proposal_id)
            rfp = one(s, Rfp, state.rfp_id)
            address, _ = shipper_address(s, rfp)
            p.status = ProposalStatus.ACCEPTED
            p.decision = "accept"
            p.reason = reason or None
            p.decided_at = accepted_at
            p.decision_email_id = state.pending_shipper_email_id
            for ln in lanes_for(s, state.rfp_id):
                if ln.status == LaneStatus.QUOTED:
                    ln.status = LaneStatus.ACCEPTED
            lanes = [  # the quoted lanes; declined ones are stored too, with their reason
                pl
                for pl in s.exec(select(ProposalLane).where(ProposalLane.proposal_id == p.id)).all()
                if pl.decline_reason is None
            ]
            attendees = [a for a in [address, get_settings().app_email] if a]
            ics = write_ics(
                p.proposal_ref,
                start,
                attendees,
                f"Kickoff for accepted proposal {p.proposal_ref} ({len(lanes)} lanes).",
            )
            meeting = s.exec(select(KickoffMeeting).where(KickoffMeeting.proposal_id == p.id)).first()
            if meeting is None:
                s.add(KickoffMeeting(proposal_id=p.id, scheduled_for=start, attendees=attendees, ics_ref=ics))
            rfp.status = RfpStatus.ACCEPTED
            rfp.waiting_on = None
            mid = one(s, EmailMessage, state.pending_shipper_email_id).message_id
            n = len(lanes)
    except Exception as e:  # §15: rolled back; keep "accepted, not stored" and alert the reviewer
        with session_scope() as s:
            one(s, Proposal, state.proposal_id).status = ProposalStatus.ACCEPTED_NOT_STORED
        record_step(
            "kickoff_and_persist",
            "persist_failed",
            status=StepStatus.ERROR,
            source_ref=f"proposal:{state.proposal_ref}",
            thread_ref=state.rfp_ref,
            reasoning=f"Database write failed and was rolled back: {e}. Proposal kept as accepted, not stored.",
        )
        raise
    mark_processed(need(state.pending_shipper_email_id, "shipper reply email"))
    record_step(
        "kickoff_and_persist",
        "persist",
        source_ref=f"email:{mid}",
        thread_ref=state.rfp_ref,
        email_message_id=state.pending_shipper_email_id,
        reasoning=f"Shipper accepted {state.proposal_ref}. Stored the proposal and {n} lane(s) in one "
        f"transaction. Kickoff proposed for {start.isoformat()} "
        f"({'time proposed by the shipper' if proposed else 'default: two days later, 10:00 UTC'}). "
        f"Reason: {reason or 'none given'}.",
        output={"kickoff": start.isoformat(), "reason": reason},
    )
    return {"outcome": "accepted"}


def kickoff_approval(state: RfpWorkflowState) -> dict:
    payload = resuming(state, CheckpointType.KICKOFF_APPROVAL)
    if payload is None:
        with session_scope() as s:
            p = one(s, Proposal, state.proposal_id)
            m = s.exec(select(KickoffMeeting).where(KickoffMeeting.proposal_id == p.id)).one()
            payload = {
                "meeting_id": m.id,
                "scheduled_for": m.scheduled_for.isoformat(),
                "attendees": m.attendees,
                "proposal_ref": p.proposal_ref,
            }
    decision = wait_for_human(
        state,
        CheckpointType.KICKOFF_APPROVAL,
        payload,
        node="kickoff_approval",
        reasoning=f"Kickoff proposed for {payload['scheduled_for']}; the invite is sent only after approval.",
    )
    reviewer = decision.get("_decided_by") or "reviewer"
    if decision.get("action") == "skip":
        record_step(
            "kickoff_approval",
            "human_skip",
            actor=Actor.HUMAN,
            source_ref=f"human:{reviewer}",
            thread_ref=state.rfp_ref,
            reasoning="Reviewer chose not to email the invite.",
        )
        return {}
    new_time = decision.get("scheduled_for")
    send_kickoff_invite(
        state.rfp_id,
        need(state.proposal_id, "proposal"),
        reviewer,
        datetime.fromisoformat(new_time) if new_time else None,
    )
    return {}


def send_kickoff_invite(rfp_id: int, proposal_id: int, reviewer: str, new_time: datetime | None = None) -> None:
    """Also used by the UI's reschedule action, which sends an updated invite."""
    with session_scope() as s:
        p = one(s, Proposal, proposal_id)
        rfp = one(s, Rfp, rfp_id)
        m = s.exec(select(KickoffMeeting).where(KickoffMeeting.proposal_id == p.id)).one()
        if new_time is not None:
            m.scheduled_for = new_time
            m.ics_ref = write_ics(
                p.proposal_ref, new_time, m.attendees, f"Kickoff for accepted proposal {p.proposal_ref}."
            )
        address, _ = shipper_address(s, rfp)
        when, ics_path, ref, rfp_ref, reply_to = m.scheduled_for, m.ics_ref, p.proposal_ref, rfp.rfp_ref, p.message_id
    if address is None:
        raise RuntimeError("Shipper is not active; nothing may be sent (D7).")
    html = (
        f"<p>Hello,</p><p>Thank you for accepting proposal <b>{escape(ref)}</b>. We have scheduled a kickoff "
        "meeting:</p>"
        + table_html(
            ["Meeting", "Details"],
            [
                ["Proposal", ref],
                ["Date", f"{when:%A %d %B %Y}"],
                ["Time", f"{when:%H:%M} UTC"],
                ["Calendar invite", f"{ref}_kickoff.ics (attached)"],
            ],
        )
        + "<p>If the time doesn't suit you, reply with a time that works and we will reschedule.</p>"
        "<p>Kind regards,<br>RFP Response Team</p>"
    )
    send_app_email(
        OutboundEmail(
            to=address,
            subject=f"Kickoff meeting for proposal {ref}",
            body="",
            html=html,
            in_reply_to=reply_to,
            references=[reply_to] if reply_to else [],
            attachments=[
                AttachmentData(
                    file_name=f"{ref}_kickoff.ics", content_type="text/calendar", content=Path(ics_path).read_bytes()
                )
            ],
        ),
        reference=ref,
        thread_ref=rfp_ref,
        node="kickoff_approval",
        reasoning=f"{reviewer} approved the kickoff invite for {when.isoformat()}.",
    )
