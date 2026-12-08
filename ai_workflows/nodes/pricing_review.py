"""pricing_review: a human enters or confirms prices for missing or unclear lanes, or declines them.

The reviewer may resolve only some lanes. Lanes left empty keep their state (missing or unclear) and the
workflow goes back to waiting for the pricing team; the reviewer can come back with "Enter prices myself".
"""

from sqlmodel import Session, select

from ai_workflows.nodes._common import resuming, wait_for_human
from ai_workflows.nodes._pricing import pricing_status
from ai_workflows.nodes.parse_pricing_replies import save_price
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import current_price, one
from models.db.tables import EmailAttachment, EmailMessage, Lane
from models.domain.enums import Actor, CheckpointType, LaneStatus
from models.workflow.state import RfpWorkflowState


def _email_view(s: Session, email_id: int) -> dict:
    """The pricing reply as the reviewer sees it: header, body, and its attachments (viewed like elsewhere)."""
    e = one(s, EmailMessage, email_id)
    atts = s.exec(select(EmailAttachment).where(EmailAttachment.email_message_id == email_id)).all()
    return {
        "id": e.id,
        "subject": e.subject,
        "from_address": e.from_address,
        "received_at": e.received_at.isoformat() if e.received_at else None,
        "body_text": (e.body_text or "")[:4000],
        "attachments": [
            {"id": a.id, "file_name": a.file_name, "content_type": a.content_type, "import_job_id": a.import_job_id}
            for a in atts
        ],
    }


def pricing_review(state: RfpWorkflowState) -> dict:
    payload = resuming(state, CheckpointType.PRICING_REVIEW)
    if payload is None:
        with session_scope() as s:
            _, missing, unclear = pricing_status(s, state.rfp_id)
            lanes, emails = [], {}
            for ln in missing + unclear:
                p = current_price(s, ln.id)
                if p and p.email_message_id and p.email_message_id not in emails:
                    emails[p.email_message_id] = _email_view(s, p.email_message_id)
                lanes.append(
                    {
                        "lane_id": ln.id,
                        "lane_ref": ln.lane_ref,
                        "origin": ln.origin,
                        "destination": ln.destination,
                        "state": "unclear" if p else "missing",
                        "price_per_ton": p.price_per_ton if p else None,
                        "currency": p.currency if p else None,
                        "reason": p.unclear_reason if p else "No price received",
                        # The reply Claude read: shown with its attachments, so the reviewer can check the price.
                        "email_id": p.email_message_id if p else None,
                        # Text of a reply with no stored email (e.g. older data): the text Claude read.
                        "raw_text": (p.raw_text[:2000] if p and not p.email_message_id else None),
                    }
                )
        payload = {"lanes": lanes, "emails": emails, "followups_sent": state.pricing_followups}
    decision = wait_for_human(
        state,
        CheckpointType.PRICING_REVIEW,
        payload,
        node="pricing_review",
        reasoning=f"{len(payload['lanes'])} lane(s) have a missing or unclear price.",
    )
    reviewer = decision.get("_decided_by") or "reviewer"
    prices = decision.get("prices") or {}
    declined = [int(x) for x in decision.get("decline") or []]
    for lane_id, p in prices.items():
        save_price(
            int(lane_id),
            price=float(p["price_per_ton"]),
            currency=p.get("currency") or "USD",
            unclear=False,
            reason=None,
            raw_text=f"Entered by {reviewer}",
            method="human",
            confidence=1.0,
            email_id=None,
        )
    with session_scope() as s:
        for lane_id in declined:
            lane = one(s, Lane, lane_id)
            lane.status = LaneStatus.DECLINED
            lane.decline_reason = "Declined at pricing review"
    record_step(
        "pricing_review",
        "human_prices",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref=state.rfp_ref,
        reasoning=decision.get("notes")
        or f"{reviewer} set {len(prices)} price(s) and declined {len(declined)} lane(s).",
        output={"prices": prices, "declined": declined},
    )
    with session_scope() as s:
        _, missing, unclear = pricing_status(s, state.rfp_id)
    if missing or unclear:  # partial save: wait for the rest instead of reopening this review at once
        record_step(
            "pricing_review",
            "wait_for_rest",
            source_ref=f"rfp:{state.rfp_ref}#pricing",
            thread_ref=state.rfp_ref,
            reasoning=f"{len(missing)} missing and {len(unclear)} unclear lane(s) left open; waiting for the "
            "pricing team. A reviewer can enter them later.",
            output={"missing": [ln.lane_ref for ln in missing], "unclear": [ln.lane_ref for ln in unclear]},
        )
        return {"branch": "wait"}
    return {"branch": "check"}
