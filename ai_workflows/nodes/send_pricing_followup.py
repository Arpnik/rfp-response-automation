"""send_pricing_followup: a reviewer asked for a follow-up; email pricing the missing lanes only."""

from ai_workflows.integrations.email.outbox import send_app_email
from ai_workflows.nodes._pricing import lane_csv, lane_rows, lane_table_text, pricing_status
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import need, pricing_request_for
from models.config.settings import get_settings
from models.domain.email import OutboundEmail
from models.workflow.state import RfpWorkflowState


def send_pricing_followup(state: RfpWorkflowState) -> dict:
    limit = get_settings().pricing_followup_max_attempts
    if state.pricing_followups >= limit:
        record_step(
            "send_pricing_followup",
            "escalate",
            source_ref=f"rfp:{state.rfp_ref}#pricing",
            thread_ref=state.rfp_ref,
            reasoning=f"{state.pricing_followups} follow-up(s) already sent (limit {limit}); a human enters "
            f"the missing prices.",
        )
        return {"branch": "pricing_review"}
    with session_scope() as s:
        _, missing, unclear = pricing_status(s, state.rfp_id)
        lanes = missing + unclear
        rows = lane_rows(s, lanes)
    if not rows:
        return {"branch": "check"}
    n = state.pricing_followups + 1
    body = (
        f"Hello Pricing team,\n\nFollow-up {n}: we still need a clear price per metric ton (USD) for the "
        f"lane(s) below. Please reply with the lane reference next to each price.\n\n"
        + lane_table_text(rows)
        + "\n\nThank you,\nRFP Response Team"
    )
    msg = send_app_email(
        OutboundEmail(
            to=get_settings().pricing_email,
            subject=f"Follow-up {n}: {len(rows)} lane(s) still need a price",
            body=body,
            attachments=[lane_csv(rows, f"{state.rfp_ref}_followup_{n}.csv")],
        ),
        reference=state.rfp_ref,
        thread_ref=state.rfp_ref,
        node="send_pricing_followup",
        reasoning=f"Reviewer requested follow-up {n} of {limit} for {len(rows)} lane(s).",
    )
    with session_scope() as s:
        for ln in lanes:
            req = need(pricing_request_for(s, ln.id), f"pricing request for {ln.lane_ref}")
            req.attempts += 1
            req.status = "followed_up"
    return {
        "pricing_followups": n,
        "branch": "wait",
        "outgoing_message_ids": [*state.outgoing_message_ids, msg.message_id],
    }
