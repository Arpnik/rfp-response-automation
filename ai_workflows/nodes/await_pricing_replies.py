"""await_pricing_replies: wait until the poller links a pricing reply, or a reviewer acts."""

from ai_workflows.nodes._common import wait_for_email
from ai_workflows.nodes._pricing import pricing_status
from ai_workflows.persistence.db import session_scope
from models.domain.enums import EmailLabel, RfpStatus
from models.workflow.state import RfpWorkflowState


def await_pricing_replies(state: RfpWorkflowState) -> dict:
    with session_scope() as s:
        priced, missing, unclear = pricing_status(s, state.rfp_id)
    email, cmd = wait_for_email(
        state,
        EmailLabel.PRICING_REPLY,
        node="await_pricing_replies",
        waiting_on="pricing",
        status=RfpStatus.AWAITING_PRICING,
        reasoning=f"Waiting for the pricing team: {len(priced)} lane(s) priced, {len(missing)} missing, "
        f"{len(unclear)} unclear. Partial replies are accepted; a reviewer can send a follow-up.",
    )
    if email is not None:
        return {
            "pending_pricing_email_id": email.id,
            "incoming_message_ids": [*state.incoming_message_ids, email.message_id],
            "branch": "parse",
        }
    if cmd.get("action") == "send_followup":
        return {"branch": "followup"}
    return {"branch": "pricing_review"}
