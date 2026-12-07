"""draft_quote (LLM: QuoteDraft) and CHECKPOINT 2: quote_approval."""

from ai_workflows.integrations.email.templates import html_to_text, sanitize_html, text_to_html
from ai_workflows.llm.client import structured_call
from ai_workflows.nodes._common import resuming, wait_for_human
from ai_workflows.nodes._proposal import fallback_quote, lane_facts, quote_fact_problems, quote_html
from ai_workflows.nodes.parse_pricing_replies import save_price
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import need, one
from models.db.tables import Proposal, Rfp
from models.domain.enums import Actor, CheckpointType, ProposalStatus, RfpStatus
from models.llm.outputs import QuoteDraft
from models.workflow.state import RfpWorkflowState


def draft_quote(state: RfpWorkflowState) -> dict:
    with session_scope() as s:
        rfp = one(s, Rfp, state.rfp_id)
        facts = lane_facts(s, state.rfp_id)
        contact, subject = rfp.sender_name, rfp.subject
    llm_facts = [{k: v for k, v in f.items() if k not in ("lane_id", "route_id")} for f in facts]
    res = structured_call(
        "quote_draft",
        QuoteDraft,
        {
            "proposal_ref": state.proposal_ref,
            "contact": contact or "unknown",
            "rfp_subject": subject,
            "lanes": llm_facts,
        },
        node="draft_quote",
        action="llm_draft",
        source_ref=f"proposal:{state.proposal_ref}",
        thread_ref=state.rfp_ref,
    )
    if res.output:
        q_subject, q_body = res.output.subject, quote_html(res.output.body, facts)
    else:
        q_subject, q_body = fallback_quote(need(state.proposal_ref, "proposal ref"), contact, facts)
        record_step(
            "draft_quote",
            "fallback_template",
            source_ref=f"proposal:{state.proposal_ref}",
            thread_ref=state.rfp_ref,
            reasoning="LLM drafting failed; used the plain template so the "
            "reviewer still has a complete draft to edit.",
        )
    with session_scope() as s:
        p = one(s, Proposal, state.proposal_id)
        p.subject, p.status = q_subject, ProposalStatus.PENDING_APPROVAL
        p.body_html, p.body = q_body, html_to_text(q_body)
    return {}


def quote_approval(state: RfpWorkflowState) -> dict:
    """CHECKPOINT 2: approve, edit text or price, redraft, or reject (nothing is sent until approved, D7)."""
    payload = resuming(state, CheckpointType.QUOTE_APPROVAL)
    if payload is None:
        with session_scope() as s:
            p = one(s, Proposal, state.proposal_id)
            facts = lane_facts(s, state.rfp_id)
            payload = {
                "proposal_id": p.id,
                "proposal_ref": p.proposal_ref,
                "subject": p.subject,
                "body": p.body,
                "body_html": p.body_html or text_to_html(p.body),  # what the reviewer edits and approves
                "lanes": facts,
                # Code check of the LLM's text against the stored facts; a warning only, never a block.
                "fact_problems": quote_fact_problems(p.body, facts),
            }
    problems = payload.get("fact_problems") or []
    decision = wait_for_human(
        state,
        CheckpointType.QUOTE_APPROVAL,
        payload,
        node="quote_approval",
        reasoning="The drafted quote is ready for review."
        + (f" Fact check: {len(problems)} problem(s): " + " ".join(problems) if problems else " Fact check passed."),
    )
    reviewer = decision.get("_decided_by") or "reviewer"
    action = decision.get("action", "approve")
    if action == "reject":
        with session_scope() as s:
            one(s, Rfp, state.rfp_id).status = RfpStatus.CLOSED
            one(s, Proposal, state.proposal_id).status = ProposalStatus.DRAFT
        record_step(
            "quote_approval",
            "human_reject",
            actor=Actor.HUMAN,
            source_ref=f"human:{reviewer}",
            thread_ref=state.rfp_ref,
            reasoning=decision.get("notes") or "Reviewer rejected the quote.",
        )
        return {"branch": "end", "outcome": "quote_rejected"}
    prices = decision.get("prices") or {}
    for lane_id, price in prices.items():
        save_price(
            int(lane_id),
            price=float(price),
            currency="USD",
            unclear=False,
            reason=None,
            raw_text=f"Edited at Checkpoint 2 by {reviewer}",
            method="human",
            confidence=1.0,
            email_id=None,
        )
    if action == "redraft" or prices:
        record_step(
            "quote_approval",
            "human_redraft",
            actor=Actor.HUMAN,
            source_ref=f"human:{reviewer}",
            thread_ref=state.rfp_ref,
            reasoning=f"{reviewer} changed {len(prices)} price(s)"
            if prices
            else f"{reviewer} asked for a new draft. The quote is redrafted so the text matches the prices.",
            output={"prices": prices},
        )
        return {"branch": "redraft"}
    edited_html = _edited_html(decision)
    edit_problems: list[str] = []
    with session_scope() as s:
        p = one(s, Proposal, state.proposal_id)
        if decision.get("subject"):
            p.subject = decision["subject"]
        if edited_html:
            p.body_html, p.body = edited_html, html_to_text(edited_html)
            edit_problems = quote_fact_problems(p.body, lane_facts(s, state.rfp_id))
    edited = edited_html or decision.get("subject")
    record_step(
        "quote_approval",
        "human_approve",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref=state.rfp_ref,
        reasoning=decision.get("notes")
        or f"{reviewer} approved the quote"
        + (" with edits." if edited else ".")
        + (f" Fact check of the edited text: {' '.join(edit_problems)}" if edit_problems else ""),
    )
    return {"branch": "send"}


def _edited_html(decision: dict) -> str | None:
    """The reviewer's edited body as safe HTML (the editor sends body_html; older clients plain text)."""
    if decision.get("body_html"):
        return sanitize_html(decision["body_html"])
    if decision.get("body"):
        return text_to_html(decision["body"])
    return None
