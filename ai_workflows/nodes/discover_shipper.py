"""discover_shipper: match the sender to a shipper record (design §8.10). No LLM decides legitimacy."""

from sqlmodel import select

from ai_workflows.llm.client import structured_call
from ai_workflows.nodes._common import resuming, set_rfp, wait_for_human
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import lanes_for, now, one, shipper_for_address
from ai_workflows.tools.shipper_matching.matcher import match_sender
from models.db.tables import EmailMessage, Rfp, Shipper, ShipperAddress
from models.domain.enums import Actor, AddressMatchSource, CheckpointType, RfpStatus, ShipperStatus
from models.llm.outputs import ContactExtraction
from models.workflow.state import RfpWorkflowState


def discover_shipper(state: RfpWorkflowState) -> dict:
    payload = resuming(state, CheckpointType.SHIPPER_REVIEW)
    if payload is not None:
        decision = wait_for_human(state, CheckpointType.SHIPPER_REVIEW, payload, node="discover_shipper", reasoning="")
        return apply_shipper_decision(state, decision, payload["pending_shipper_id"], payload["sender"])
    with session_scope() as s:
        rfp = one(s, Rfp, state.rfp_id)
        sender = rfp.sender_address.lower()
        email = s.get(EmailMessage, rfp.email_message_id) if rfp.email_message_id else None
        addresses = {a.email: (a, one(s, Shipper, a.shipper_id)) for a in s.exec(select(ShipperAddress)).all()}
    match = match_sender(sender, {e: (a.match_source, sh.status, sh.id, sh.name) for e, (a, sh) in addresses.items()})
    record_step(
        "discover_shipper",
        f"match:{match.kind}",
        source_ref=f"sender:{sender}",
        thread_ref=state.rfp_ref,
        email_message_id=email.id if email else None,
        reasoning=match.reasoning,
        output={"kind": match.kind, "shipper_id": match.shipper_id},
    )

    if match.kind == "approved":
        set_rfp(state.rfp_id, shipper_id=match.shipper_id)
        return {"shipper_id": match.shipper_id, "branch": "next"}
    if match.kind == "blocked":
        set_rfp(state.rfp_id, status=RfpStatus.BLOCKED, shipper_id=match.shipper_id)
        return {"outcome": "blocked", "branch": "end"}

    # Unknown sender, or a new address on a known domain: prefill the review form.
    name, company = None, None
    if email is not None:
        res = structured_call(
            "contact_extraction",
            ContactExtraction,
            {
                "message_id": email.message_id,
                "from_header": f"{email.from_name or ''} <{email.from_address}>",
                "body": email.body_text[-1500:],
            },
            node="discover_shipper",
            action="extract_contact",
            source_ref=f"email:{email.message_id}",
            thread_ref=state.rfp_ref,
            email_message_id=email.id,
        )
        if res.output:
            name, company = res.output.sender_name, res.output.company_name
    with session_scope() as s:
        existing = shipper_for_address(s, sender)
        if existing is None:
            shipper = Shipper(
                name=name or (email.from_name if email else None) or sender,
                company=company,
                status=ShipperStatus.PENDING_REVIEW,
            )
            s.add(shipper)
            s.flush()
            s.add(ShipperAddress(shipper_id=shipper.id, email=sender, match_source=AddressMatchSource.SUGGESTED))
            pending_id = shipper.id
        else:
            pending_id = existing[0].id
        rfp = one(s, Rfp, state.rfp_id)
        rfp.status = RfpStatus.PENDING_REVIEW
        rfp.sender_name = name
        lanes = [
            {
                "lane_ref": ln.lane_ref,
                "origin": ln.origin,
                "destination": ln.destination,
                "tons": ln.tons,
                "max_transit_days": ln.max_transit_days,
            }
            for ln in lanes_for(s, state.rfp_id)
        ]
    payload = {
        "pending_shipper_id": pending_id,
        "sender": sender,
        "domain": sender.split("@")[-1],
        "name": name,
        "company": company,
        "suggested_shipper_id": match.suggested_shipper_id,
        "suggested_shipper_name": match.suggested_shipper_name,
        "lanes": lanes[:200],
        "signals": {
            "spf": email.spf if email else None,
            "dkim": email.dkim if email else None,
            "dmarc": email.dmarc if email else None,
            "spam": email.spam_verdict if email else None,
        },
        "warnings": match.warnings_for(
            email.spf if email else None,
            email.dkim if email else None,
            email.dmarc if email else None,
            email.spam_verdict if email else None,
        ),
    }
    decision = wait_for_human(
        state, CheckpointType.SHIPPER_REVIEW, payload, node="discover_shipper", reasoning=match.reasoning
    )
    return apply_shipper_decision(state, decision, pending_id, sender)


def apply_shipper_decision(state: RfpWorkflowState, decision: dict, pending_id: int, sender: str) -> dict:
    action = decision.get("action")
    reviewer = decision.get("_decided_by") or "reviewer"
    with session_scope() as s:
        pending = one(s, Shipper, pending_id)
        addr = s.exec(select(ShipperAddress).where(ShipperAddress.email == sender)).one()
        rfp = one(s, Rfp, state.rfp_id)
        if action == "block":
            pending.status = ShipperStatus.BLOCKED
            rfp.status = RfpStatus.BLOCKED
            rfp.shipper_id = pending.id
            shipper_id, outcome = pending.id, "blocked"
        elif action == "link":
            target = one(s, Shipper, int(decision["shipper_id"]))
            addr.shipper_id = target.id
            addr.match_source = AddressMatchSource.LINKED
            if pending.id != target.id and pending.status == ShipperStatus.PENDING_REVIEW:
                s.delete(pending)
            rfp.shipper_id = target.id
            rfp.status = RfpStatus.IN_PROGRESS
            shipper_id, outcome = target.id, None
        else:  # approve as a new shipper
            pending.status = ShipperStatus.ACTIVE
            pending.name = decision.get("name") or pending.name
            pending.company = decision.get("company") or pending.company
            pending.approved_by = reviewer
            pending.approved_at = now()
            addr.match_source = AddressMatchSource.APPROVED
            rfp.shipper_id = pending.id
            rfp.status = RfpStatus.IN_PROGRESS
            shipper_id, outcome = pending.id, None
    record_step(
        "discover_shipper",
        f"human:{action}",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref=state.rfp_ref,
        reasoning=decision.get("notes") or f"Reviewer chose to {action} {sender}.",
        output={"action": action, "shipper_id": shipper_id},
    )
    if outcome == "blocked":
        return {"shipper_id": shipper_id, "outcome": "blocked", "branch": "end"}
    return {"shipper_id": shipper_id, "branch": "next"}
