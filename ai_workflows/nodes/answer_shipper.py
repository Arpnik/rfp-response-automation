"""answer_shipper: the agent drafts an answer, a human edits and approves it, then it is sent."""

from ai_workflows.integrations.email.templates import text_to_html
from ai_workflows.llm.client import structured_call
from ai_workflows.nodes._common import resuming, wait_for_human
from ai_workflows.nodes._proposal import lane_facts
from ai_workflows.nodes.request_clarification import _send_or_skip
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import one
from models.db.tables import EmailMessage
from models.domain.enums import CheckpointType
from models.llm.outputs import EmailDraft
from models.workflow.state import RfpWorkflowState


def answer_shipper(state: RfpWorkflowState) -> dict:
    payload = resuming(state, CheckpointType.ANSWER_SHIPPER)
    if payload is None:
        with session_scope() as s:
            e = one(s, EmailMessage, state.pending_shipper_email_id)
            mid, body = e.message_id, e.body_text
            facts = [
                {k: v for k, v in f.items() if k not in ("lane_id", "route_id")} for f in lane_facts(s, state.rfp_id)
            ]
        res = structured_call(
            "answer_draft",
            EmailDraft,
            {"proposal_ref": state.proposal_ref, "facts": facts, "message_id": mid, "body": body},
            node="answer_shipper",
            action="llm_draft",
            source_ref=f"email:{mid}",
            thread_ref=state.rfp_ref,
            email_message_id=state.pending_shipper_email_id,
        )
        subject = res.output.subject if res.output else f"Re: proposal {state.proposal_ref}"
        text = (
            res.output.body if res.output else "Hello,\n\n[Write the answer here]\n\nKind regards,\nRFP Response Team"
        )
        question = (state.last_classification or {}).get("question") or body
        payload = {
            "email_id": state.pending_shipper_email_id,
            "question": question,
            "shipper_reply": body,
            "subject": subject,
            "body": text,
            "body_html": text_to_html(text),
        }
    decision = wait_for_human(
        state,
        CheckpointType.ANSWER_SHIPPER,
        payload,
        node="answer_shipper",
        reasoning="The shipper asked a question; the agent drafted an answer.",
    )
    return _send_or_skip(state, decision, payload, node="answer_shipper", kind="answer")
