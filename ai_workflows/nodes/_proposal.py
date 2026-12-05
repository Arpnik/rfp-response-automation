"""Shared proposal helpers: lane facts for drafting and the shipper's approved address."""

from sqlmodel import Session

from ai_workflows.persistence.repo import approved_address, current_price, lanes_for, selected_route
from models.db.tables import Rfp, Shipper
from models.domain.enums import LaneStatus, Service, ShipperStatus


def lane_facts(s: Session, rfp_id: int) -> list[dict]:
    facts = []
    for ln in lanes_for(s, rfp_id):
        if ln.status == LaneStatus.DECLINED:
            facts.append(
                {
                    "lane_id": ln.id,
                    "lane_reference": ln.lane_ref,
                    "origin": ln.origin,
                    "destination": ln.destination,
                    "tons": ln.tons,
                    "quoted": False,
                    "reason_not_served": ln.decline_reason or "No feasible route",
                }
            )
            continue
        r = selected_route(s, ln.id)
        p = current_price(s, ln.id)
        requested = [x for x in ln.parsed_requirements if x != Service.STANDARD_GENERAL_CARGO]
        unmet = r.services_unmet if r else requested
        facts.append(
            {
                "lane_id": ln.id,
                "lane_reference": ln.lane_ref,
                "origin": ln.origin,
                "destination": ln.destination,
                "tons": ln.tons,
                "quoted": True,
                "route": r.path if r else None,
                "route_id": r.id if r else None,
                "transit_days": r.total_transit_days if r else None,
                "max_transit_days": ln.max_transit_days,
                "services_requested": ln.parsed_requirements,
                "requirements_notes": ln.requirements_notes,
                "services_fulfilled": [x for x in ln.parsed_requirements if x not in unmet],
                "services_not_fulfilled": unmet,
                "price_per_ton": p.price_per_ton if p else None,
                "currency": p.currency if p else "USD",
                "total_price": round(p.price_per_ton * ln.tons, 2) if p and p.price_per_ton else None,
            }
        )
    return facts


def shipper_address(s: Session, rfp: Rfp) -> tuple[str | None, Shipper | None]:
    shipper = s.get(Shipper, rfp.shipper_id) if rfp.shipper_id else None
    if shipper is None or shipper.status != ShipperStatus.ACTIVE:
        return None, shipper
    return approved_address(s, shipper.id, prefer=rfp.sender_address), shipper


def fallback_quote(proposal_ref: str, contact: str | None, facts: list[dict]) -> tuple[str, str]:
    """Deterministic draft used when the LLM fails, so the reviewer always has something to edit."""
    lines = [
        f"Dear {contact or 'Customer'},",
        "",
        f"Thank you for your request. Proposal reference: {proposal_ref}",
        "",
    ]
    for f in facts:
        if not f["quoted"]:
            lines.append(
                f"{f['lane_reference']} {f['origin']} → {f['destination']}: we cannot serve this lane "
                f"({f['reason_not_served']})."
            )
            continue
        lines.append(f"{f['lane_reference']} {f['origin']} → {f['destination']}")
        lines.append(f"  Route: {f['route']} ({f['transit_days']} days)")
        lines.append(f"  Services fulfilled: {', '.join(f['services_fulfilled']) or 'none requested'}")
        if f["services_not_fulfilled"]:
            lines.append(f"  Services NOT available: {', '.join(f['services_not_fulfilled'])}")
        lines.append(f"  Price: {f['price_per_ton']} {f['currency']} per ton")
    lines += [
        "",
        "Please reply to this email, keeping the proposal reference in the subject, and state ACCEPT or "
        "REJECT. A short reason is welcome but optional.",
        "",
        "Kind regards,",
        "RFP Response Team",
    ]
    return f"Proposal {proposal_ref} for your air freight request", "\n".join(lines)
