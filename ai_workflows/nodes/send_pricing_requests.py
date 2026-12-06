"""send_pricing_requests: ONE email per RFP to pricing, with a lane table and CSV (user decision on A1).

Approval: Checkpoint 1 (route plan) is the recorded approval for this email (D7).
"""

from ai_workflows.integrations.email.outbox import send_app_email
from ai_workflows.nodes._common import set_rfp
from ai_workflows.nodes._pricing import lane_csv, lane_rows, lane_table_text, priceable_lanes
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import now, pricing_request_for
from models.config.settings import get_settings
from models.db.tables import PricingRequest
from models.domain.email import OutboundEmail
from models.domain.enums import RfpStatus
from models.workflow.state import RfpWorkflowState

INTRO = """Hello Pricing team,

Please quote a price per metric ton (USD) for each lane below. Each lane has its own lane reference.
Partial replies are fine: send prices for some lanes now and the rest later. Please keep the lane
reference next to each price. Either reply to this same email, or if you write a new email, keep the
reference in its subject line. A CSV with the same lanes
is attached; you may fill in its price_per_ton column and send it back instead.

Lane reference | Route | Tons | Services | Transit
"""


def send_pricing_requests(state: RfpWorkflowState) -> dict:
    with session_scope() as s:
        lanes = [ln for ln in priceable_lanes(s, state.rfp_id) if pricing_request_for(s, ln.id) is None]
        rows = lane_rows(s, lanes)
    if not rows:
        return {}
    body = INTRO + lane_table_text(rows) + "\n\nThank you,\nRFP Response Team"
    msg = send_app_email(
        OutboundEmail(
            to=get_settings().pricing_email,
            subject=f"Pricing request: {len(rows)} lane(s)",
            body=body,
            attachments=[lane_csv(rows, f"{state.rfp_ref}_pricing_request.csv")],
        ),
        reference=state.rfp_ref,
        thread_ref=state.rfp_ref,
        node="send_pricing_requests",
        reasoning=f"Checkpoint 1 approved; one pricing request for {len(rows)} lane(s), each with its lane reference.",
    )
    with session_scope() as s:
        for ln in lanes:
            s.add(
                PricingRequest(
                    lane_id=ln.id,
                    sent_at=now(),
                    message_id=msg.message_id,
                    body=lane_table_text([r for r in rows if r["lane_reference"] == ln.lane_ref]),
                )
            )
    set_rfp(state.rfp_id, status=RfpStatus.AWAITING_PRICING)
    return {"outgoing_message_ids": [*state.outgoing_message_ids, msg.message_id]}
