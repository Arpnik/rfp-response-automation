"""record_rejection: the proposal is rejected; the reason is stored, or null if none was given (A8)."""

from ai_workflows.nodes._common import mark_processed
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import lanes_for, need, now, one
from models.db.tables import EmailMessage, Proposal, Rfp
from models.domain.enums import LaneStatus, ProposalStatus, RfpStatus
from models.workflow.state import RfpWorkflowState


def record_rejection(state: RfpWorkflowState) -> dict:
    reason = (state.last_classification or {}).get("reason")
    with session_scope() as s:
        p = one(s, Proposal, state.proposal_id)
        p.status = ProposalStatus.REJECTED
        p.decision = "reject"
        p.reason = reason or None
        p.decided_at = now()
        p.decision_email_id = state.pending_shipper_email_id
        for ln in lanes_for(s, state.rfp_id):
            if ln.status == LaneStatus.QUOTED:
                ln.status = LaneStatus.REJECTED
        rfp = one(s, Rfp, state.rfp_id)
        rfp.status = RfpStatus.REJECTED
        rfp.waiting_on = None
        mid = one(s, EmailMessage, state.pending_shipper_email_id).message_id
    mark_processed(need(state.pending_shipper_email_id, "shipper reply email"))
    record_step(
        "record_rejection",
        "reject",
        source_ref=f"email:{mid}",
        thread_ref=state.rfp_ref,
        email_message_id=state.pending_shipper_email_id,
        reasoning=f"Shipper rejected {state.proposal_ref}. Reason: {reason or 'none given (stored as null)'}.",
        output={"reason": reason},
    )
    return {"outcome": "rejected"}
