"""request_clarification: LLM drafts, a human approves (D7), then the email goes to the shipper."""

from ai_workflows.integrations.email.outbox import send_app_email
from ai_workflows.integrations.email.templates import sanitize_html, text_to_html
from ai_workflows.llm.client import structured_call
from ai_workflows.nodes._common import mark_processed, resuming, wait_for_human
from ai_workflows.nodes._proposal import shipper_address
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import need, now, one
from models.db.tables import EmailMessage, Proposal, Rfp
from models.domain.email import OutboundEmail
from models.domain.enums import Actor, CheckpointType
from models.llm.outputs import EmailDraft
from models.workflow.state import RfpWorkflowState


def request_clarification(state: RfpWorkflowState) -> dict:
    payload = resuming(state, CheckpointType.CLARIFICATION_APPROVAL)
    if payload is None:
        problem = (state.last_classification or {}).get("problem") or "the decision is unclear"
        with session_scope() as s:
            e = one(s, EmailMessage, state.pending_shipper_email_id)
            mid, body = e.message_id, e.body_text
        res = structured_call(
            "clarification_draft",
            EmailDraft,
            {"problem": problem, "proposal_ref": state.proposal_ref, "message_id": mid, "body": body},
            node="request_clarification",
            action="llm_draft",
            source_ref=f"email:{mid}",
            thread_ref=state.rfp_ref,
            email_message_id=state.pending_shipper_email_id,
        )
        if res.output:
            subject, text = res.output.subject, res.output.body
        else:
            subject = f"Your reply to proposal {state.proposal_ref}"
            text = (
                f"Hello,\n\nThank you for your reply. To process it, please reply to the proposal email keeping "
                f"the reference {state.proposal_ref} in the subject, and state ACCEPT or REJECT. A reason is "
                f"optional.\n\nKind regards,\nRFP Response Team"
            )
        payload = {
            "email_id": state.pending_shipper_email_id,
            "shipper_reply": body,
            "problem": problem,
            "subject": subject,
            "body": text,
            "body_html": text_to_html(text),
            "classification": state.last_classification,
        }
    decision = wait_for_human(
        state,
        CheckpointType.CLARIFICATION_APPROVAL,
        payload,
        node="request_clarification",
        reasoning=f"The shipper's reply can't be processed: {payload['problem']}.",
    )
    return _send_or_skip(state, decision, payload, node="request_clarification", kind="clarification")


def _send_or_skip(state: RfpWorkflowState, decision: dict, payload: dict, *, node: str, kind: str) -> dict:
    reviewer = decision.get("_decided_by") or "reviewer"
    email_id = payload["email_id"]
    if decision.get("action") == "skip":
        mark_processed(email_id)
        record_step(
            node,
            "human_skip",
            actor=Actor.HUMAN,
            source_ref=f"human:{reviewer}",
            thread_ref=state.rfp_ref,
            reasoning=decision.get("notes") or f"{reviewer} chose not to send the {kind}.",
        )
        return {"branch": "wait", "pending_shipper_email_id": None}
    with session_scope() as s:
        rfp = one(s, Rfp, state.rfp_id)
        address, _ = shipper_address(s, rfp)
        e = one(s, EmailMessage, email_id)
        reply_to = e.message_id
    if address is None:
        raise RuntimeError("Shipper is not active; nothing may be sent (D7).")
    msg = send_app_email(
        OutboundEmail(
            to=address,
            subject=decision.get("subject") or payload["subject"],
            body="",
            html=_approved_html(decision, payload),
            in_reply_to=reply_to,
            references=[reply_to],
        ),
        reference=need(state.proposal_ref, "proposal ref"),
        thread_ref=state.rfp_ref,
        node=node,
        reasoning=f"{reviewer} approved the {kind}.",
    )
    with session_scope() as s:
        one(s, Proposal, state.proposal_id).last_sent_at = now()  # waiting time restarts (§8.7)
    mark_processed(email_id)
    return {
        "branch": "wait",
        "pending_shipper_email_id": None,
        "outgoing_message_ids": [*state.outgoing_message_ids, msg.message_id],
    }


def _approved_html(decision: dict, payload: dict) -> str:
    """The approved email body as safe HTML: the editor's HTML, or plain text from older clients."""
    if decision.get("body_html"):
        return sanitize_html(decision["body_html"])
    if decision.get("body"):
        return text_to_html(decision["body"])
    return payload.get("body_html") or text_to_html(payload["body"])
