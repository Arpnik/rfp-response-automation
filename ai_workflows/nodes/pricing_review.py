"""pricing_review: a human enters or confirms prices for missing or unclear lanes, or declines them.

The reviewer may resolve only some lanes. Lanes left empty keep their state (missing or unclear) and the
workflow goes back to waiting for the pricing team; the reviewer can come back with "Enter prices myself".
"""

from ai_workflows.nodes._common import resuming, wait_for_human
from ai_workflows.nodes._pricing import pricing_status
from ai_workflows.nodes.parse_pricing_replies import save_price
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import current_price, one
from models.db.tables import Lane
from models.domain.enums import Actor, CheckpointType, LaneStatus
from models.workflow.state import RfpWorkflowState


def pricing_review(state: RfpWorkflowState) -> dict:
    payload = resuming(state, CheckpointType.PRICING_REVIEW)
    if payload is None:
        with session_scope() as s:
            _, missing, unclear = pricing_status(s, state.rfp_id)
            lanes = []
            for ln in missing + unclear:
                p = current_price(s, ln.id)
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
                        "raw_text": (p.raw_text[:2000] if p else None),
                    }
                )
        payload = {"lanes": lanes, "followups_sent": state.pricing_followups}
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
