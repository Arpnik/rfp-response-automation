"""create_lane_references: register each approved lane's reference as a pricing reference (D10).

Lane codes were generated at ingest (user decision); from here on a reply quoting them is accepted
only from the pricing address.
"""

from ai_workflows.nodes._pricing import priceable_lanes
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import add_reference, one
from models.config.settings import get_settings
from models.db.tables import Rfp
from models.domain.enums import ReferenceKind
from models.workflow.state import RfpWorkflowState


def create_lane_references(state: RfpWorkflowState) -> dict:
    pricing = get_settings().pricing_email.lower()
    with session_scope() as s:
        lanes = priceable_lanes(s, state.rfp_id)
        for ln in lanes:
            add_reference(
                s, ln.lane_ref, ReferenceKind.LANE, rfp_id=state.rfp_id, lane_id=ln.id, expected_sender=pricing
            )
        refs = {str(ln.id): ln.lane_ref for ln in lanes}
        # The RFP code too, before pricing: a pricing reply that names only the RFP (prices in an attached
        # sheet, or lanes by airport) is then recognised as coming from the pricing address.
        rfp = one(s, Rfp, state.rfp_id)
        add_reference(s, rfp.rfp_ref, ReferenceKind.RFP, rfp_id=rfp.id, expected_sender=rfp.sender_address.lower())
    record_step(
        "create_lane_references",
        "register",
        source_ref=f"rfp:{state.rfp_ref}",
        thread_ref=state.rfp_ref,
        reasoning=f"Registered {len(refs)} lane references; replies quoting them must come from "
        f"{pricing or 'the pricing address'}.",
        output={"count": len(refs)},
    )
    return {"lane_refs": refs}
