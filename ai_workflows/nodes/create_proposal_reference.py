"""create_proposal_reference: one proposal per RFP with a PRP- reference expected from the shipper (D10)."""

from sqlmodel import select

from ai_workflows.nodes._proposal import shipper_address
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import add_reference, one, proposal_for
from ai_workflows.tools.references.codes import new_proposal_ref
from models.db.tables import Proposal, Reference, Rfp
from models.domain.enums import ProposalStatus, ReferenceKind
from models.workflow.state import RfpWorkflowState


def create_proposal_reference(state: RfpWorkflowState) -> dict:
    with session_scope() as s:
        existing = proposal_for(s, state.rfp_id)
        if existing and existing.status in (ProposalStatus.DRAFT, ProposalStatus.PENDING_APPROVAL):
            return {"proposal_id": existing.id, "proposal_ref": existing.proposal_ref}
        rfp = one(s, Rfp, state.rfp_id)
        address, _ = shipper_address(s, rfp)
        ref = new_proposal_ref(lambda r: s.exec(select(Reference).where(Reference.ref == r)).first() is not None)
        p = Proposal(rfp_id=rfp.id, proposal_ref=ref, status=ProposalStatus.DRAFT)
        s.add(p)
        s.flush()
        add_reference(
            s,
            ref,
            ReferenceKind.PROPOSAL,
            rfp_id=rfp.id,
            proposal_id=p.id,
            expected_sender=address or rfp.sender_address.lower(),
        )
        add_reference(s, rfp.rfp_ref, ReferenceKind.RFP, rfp_id=rfp.id, expected_sender=rfp.sender_address.lower())
        pid = p.id
    record_step(
        "create_proposal_reference",
        "create",
        source_ref=f"rfp:{state.rfp_ref}",
        thread_ref=state.rfp_ref,
        reasoning=f"Every lane is priced or declined; created proposal {ref}. Replies quoting it are "
        f"accepted only from {address}.",
        output={"proposal_ref": ref},
    )
    return {"proposal_id": pid, "proposal_ref": ref}
