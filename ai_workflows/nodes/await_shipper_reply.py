"""await_shipper_reply: wait until the poller links the shipper's reply. The UI shows days waiting (§8.7)."""

from ai_workflows.nodes._common import wait_for_email
from models.domain.enums import EmailLabel, RfpStatus
from models.workflow.state import RfpWorkflowState


def await_shipper_reply(state: RfpWorkflowState) -> dict:
    email, _cmd = wait_for_email(state, EmailLabel.SHIPPER_REPLY, node="await_shipper_reply", waiting_on="shipper",
                                 status=RfpStatus.AWAITING_SHIPPER,
                                 reasoning=f"Quote {state.proposal_ref} sent; waiting for the shipper to accept or "
                                           f"reject. No reminders are sent automatically.")
    if email is None:
        return {"branch": "wait"}
    return {"pending_shipper_email_id": email.id,
            "incoming_message_ids": [*state.incoming_message_ids, email.message_id], "branch": "classify"}
