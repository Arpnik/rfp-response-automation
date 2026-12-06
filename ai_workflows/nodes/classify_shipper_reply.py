"""classify_shipper_reply (LLM: ShipperReplyClassification) and its routing rules (design §8.6)."""

from datetime import UTC, datetime

from sqlmodel import select

from ai_workflows.llm.client import structured_call
from ai_workflows.nodes._common import mark_processed
from ai_workflows.nodes._proposal import lane_facts
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import aware, now, one
from ai_workflows.tools.references.codes import find_references, mentions_reference
from models.config.settings import get_settings
from models.db.tables import EmailMessage, Proposal, Reference, ReviewItem
from models.domain.enums import ReviewReason, ShipperIntent
from models.llm.outputs import ShipperReplyClassification
from models.workflow.state import RfpWorkflowState


def classify_shipper_reply(state: RfpWorkflowState) -> dict:
    threshold = get_settings().triage_min_confidence
    with session_scope() as s:
        email = one(s, EmailMessage, state.pending_shipper_email_id)
        prop = one(s, Proposal, state.proposal_id)
        prop.last_reply_at = email.received_at or now()
        mid, frm, subj, body, eid = (
            email.message_id,
            f"{email.from_name or ''} <{email.from_address}>",
            email.subject,
            email.body_text,
            email.id,
        )
        # The full proposal as quoted, so the model knows what "both lanes" or "the quote" refers to.
        sent = aware(prop.sent_at)
        proposal = {
            "proposal_ref": prop.proposal_ref,
            "proposal_sent_at": sent.isoformat() if sent else "not recorded",
            "proposal_subject": prop.subject,
            "proposal_lanes": [
                {k: v for k, v in f.items() if k not in ("lane_id", "route_id")} for f in lane_facts(s, state.rfp_id)
            ],
        }
    res = structured_call(
        "shipper_reply",
        ShipperReplyClassification,
        {
            "message_id": mid,
            "from_header": frm,
            "subject": subj,
            "body": body,
            "today": datetime.now(UTC).strftime("%A %Y-%m-%d"),
            **proposal,
        },
        node="classify_shipper_reply",
        action="llm_classify",
        source_ref=f"email:{mid}",
        thread_ref=state.rfp_ref,
        email_message_id=eid,
        threshold=threshold,
    )
    out = res.output
    # The reference is checked deterministically too: the model may only report one that is in the text.
    # This proposal's own code also counts when retyped loosely ("PRP - 3DP4", "prp3dp4"); other codes must
    # be written exactly, so a stray "PRP - something" is never read as a reference.
    text_refs = [r for r in find_references(subj, body) if r.startswith("PRP-")]
    own = state.proposal_ref and mentions_reference(state.proposal_ref, subj, body)
    ref = (out.proposal_reference or "").upper().replace(" ", "") if out and out.proposal_reference else None
    if ref and ref not in text_refs and not (own and ref == state.proposal_ref):
        ref = None
    if ref is None and own:
        ref = state.proposal_ref
    if ref is None and text_refs:
        ref = text_refs[0]
    cls = out.model_dump(mode="json") if out else None

    if ref and ref != state.proposal_ref:
        with session_scope() as s:
            known = s.exec(select(Reference).where(Reference.ref == ref)).first()
            s.add(
                ReviewItem(
                    email_message_id=eid,
                    reason=ReviewReason.UNKNOWN_REFERENCE if not known else ReviewReason.MULTIPLE_REFERENCES,
                    detail=f"Reply in the thread of {state.proposal_ref} quotes {ref}.",
                )
            )
            one(s, EmailMessage, eid).current_label = "needs_review"
        mark_processed(eid)
        record_step(
            "classify_shipper_reply",
            "reference_mismatch",
            source_ref=f"email:{mid}",
            thread_ref=state.rfp_ref,
            email_message_id=eid,
            reasoning=f"Reply quotes {ref}, not {state.proposal_ref}; sent to a human.",
        )
        return {"branch": "wait", "pending_shipper_email_id": None, "last_classification": cls}

    if out is None or ref is None or out.intent == ShipperIntent.OTHER or not res.accepted:
        problem = []
        if ref is None:
            problem.append("the proposal reference is missing")
        if out is None or out.intent == ShipperIntent.OTHER or not res.accepted:
            problem.append("the decision is unclear")
        return {"branch": "clarify", "last_classification": {**(cls or {}), "problem": " and ".join(problem)}}

    if out.intent == ShipperIntent.QUESTION:
        return {"branch": "question", "last_classification": cls}
    if out.intent == ShipperIntent.REJECT:
        return {"branch": "reject", "last_classification": cls}
    return {"branch": "accept", "last_classification": cls}
