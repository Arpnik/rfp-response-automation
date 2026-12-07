"""send_quote: email the approved quote to the approved shipper address; record the sent time."""

from ai_workflows.integrations.email.outbox import send_app_email
from ai_workflows.integrations.email.templates import text_to_html
from ai_workflows.nodes._pricing import lane_csv
from ai_workflows.nodes._proposal import lane_facts, shipper_address
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import need, now, one
from models.db.tables import EmailMessage, Lane, Proposal, ProposalLane, Rfp
from models.domain.email import OutboundEmail
from models.domain.enums import LaneStatus, ProposalStatus, RfpStatus
from models.workflow.state import RfpWorkflowState


class ShipperNotActiveError(RuntimeError):
    pass


def send_quote(state: RfpWorkflowState) -> dict:
    with session_scope() as s:
        rfp = one(s, Rfp, state.rfp_id)
        address, shipper = shipper_address(s, rfp)
        if address is None:
            # Hard guard (§7.1): never send a quote to a shipper that isn't active.
            raise ShipperNotActiveError(
                f"Shipper for {rfp.rfp_ref} is not active ({shipper.status if shipper else 'none'}); quote not sent."
            )
        p = one(s, Proposal, state.proposal_id)
        facts = lane_facts(s, state.rfp_id)
        orig = s.get(EmailMessage, rfp.email_message_id) if rfp.email_message_id else None
        in_reply_to = orig.message_id if orig else None
        subject, html = p.subject, p.body_html or text_to_html(p.body)
    rows = [
        {
            "lane_reference": f["lane_reference"],
            "origin": f["origin"],
            "destination": f["destination"],
            "route": f.get("route") or "NOT SERVED",
            "tons": f["tons"],
            "services_required": "; ".join(f.get("services_requested") or []),
            "services_unmet": "; ".join(f.get("services_not_fulfilled") or []),
            "total_transit_days": f.get("transit_days") or "",
            "max_transit_days": f.get("max_transit_days") or "",
            "price_per_ton": f.get("price_per_ton") or "",
            "currency": f.get("currency") or "",
        }
        for f in facts
    ]
    msg = send_app_email(
        OutboundEmail(
            to=address,
            subject=subject,
            body="",
            html=html,
            in_reply_to=in_reply_to,
            references=[in_reply_to] if in_reply_to else [],
            attachments=[lane_csv(rows, f"{state.proposal_ref}_quote.csv")],
        ),
        reference=need(state.proposal_ref, "proposal ref"),
        thread_ref=state.rfp_ref,
        node="send_quote",
        reasoning=f"Checkpoint 2 approved; quote sent to the approved address {address}.",
    )
    with session_scope() as s:
        p = one(s, Proposal, state.proposal_id)
        p.status = ProposalStatus.SENT
        p.sent_at = p.last_sent_at = now()
        p.message_id = msg.message_id
        for f in facts:
            if f["quoted"]:
                s.add(
                    ProposalLane(
                        proposal_id=p.id,
                        lane_id=f["lane_id"],
                        route_id=f["route_id"],
                        price_per_ton=f["price_per_ton"],
                        currency=f["currency"] or "USD",
                        total_price=f["total_price"],
                        services_fulfilled=f["services_fulfilled"],
                        services_not_fulfilled=f["services_not_fulfilled"],
                    )
                )
                one(s, Lane, f["lane_id"]).status = LaneStatus.QUOTED
            else:  # declined lanes are part of what was proposed, so the stored proposal matches the email
                s.add(ProposalLane(proposal_id=p.id, lane_id=f["lane_id"], decline_reason=f["reason_not_served"]))
        one(s, Rfp, state.rfp_id).status = RfpStatus.AWAITING_SHIPPER
    return {"outgoing_message_ids": [*state.outgoing_message_ids, msg.message_id]}
