"""Build API responses from database rows."""

from datetime import UTC, datetime

from sqlmodel import Session, col, select

from ai_workflows.nodes._common import HUMAN_ACTION
from ai_workflows.nodes._pricing import pricing_status
from ai_workflows.persistence.repo import (
    aware,
    current_price,
    lanes_for,
    one,
    pending_checkpoints,
    proposal_for,
    routes_for,
    selected_route,
)
from models.api.response.checkpoint import CheckpointResponse
from models.api.response.import_job import ImportJobResponse
from models.api.response.lane_detail import LaneDetailResponse, PriceView, RouteView
from models.api.response.proposal import KickoffView, ProposalResponse
from models.api.response.rfp import RfpResponse
from models.api.response.rfp_detail import LaneSummary
from models.db.tables import (
    Checkpoint,
    ImportJob,
    KickoffMeeting,
    Lane,
    PricingRequest,
    PricingResponse,
    Proposal,
    ProposalLane,
    Rfp,
    RouteRow,
    Shipper,
)
from models.domain.enums import ImportDataset, ProposalStatus, RfpStatus
from models.imports.rows import CANONICAL_FIELDS


def import_job_view(job: ImportJob, **extra) -> ImportJobResponse:
    return ImportJobResponse(
        **job.model_dump(exclude={"rows", "stored_path", "source_ref"}),
        canonical_fields=CANONICAL_FIELDS[ImportDataset(job.dataset)],
        **extra,
    )


ENDED = (RfpStatus.CLOSED, RfpStatus.REJECTED)


def waiting_on(rfp: Rfp) -> str | None:
    """Nobody is waited on once an RFP is closed or rejected, whatever the last paused step left behind."""
    return None if rfp.status in ENDED else rfp.waiting_on


def rfp_view(s: Session, rfp: Rfp) -> RfpResponse:
    shipper = s.get(Shipper, rfp.shipper_id) if rfp.shipper_id else None
    prop = proposal_for(s, rfp.id)
    return RfpResponse(
        id=rfp.id,
        rfp_ref=rfp.rfp_ref,
        sender_address=rfp.sender_address,
        sender_name=rfp.sender_name,
        subject=rfp.subject,
        status=rfp.status,
        waiting_on=waiting_on(rfp),
        current_checkpoint=None if rfp.status in ENDED else rfp.current_checkpoint,
        received_at=aware(rfp.received_at),
        lane_count=len(lanes_for(s, rfp.id)),
        shipper_id=rfp.shipper_id,
        shipper_name=shipper.name if shipper else None,
        proposal_ref=prop.proposal_ref if prop else None,
        pending_checkpoints=len(pending_checkpoints(s, rfp.id)),
    )


def checkpoint_view(cp: Checkpoint, rfp_ref: str) -> CheckpointResponse:
    return CheckpointResponse(
        id=cp.id,
        rfp_ref=rfp_ref,
        type=cp.type,
        status=cp.status,
        payload=cp.payload,
        decision=cp.decision,
        decided_by=cp.decided_by,
        decided_at=aware(cp.decided_at),
        notes=cp.notes,
        created_at=aware(cp.created_at),
        human_action=HUMAN_ACTION.get(cp.type, cp.type),
    )


def route_view(r: RouteRow) -> RouteView:
    return RouteView(**r.model_dump(include=set(RouteView.model_fields)))


def lane_summary(s: Session, ln: Lane) -> LaneSummary:
    r = selected_route(s, ln.id)
    p = current_price(s, ln.id)
    return LaneSummary(
        id=ln.id,
        seq=ln.seq,
        lane_ref=ln.lane_ref,
        origin=ln.origin,
        destination=ln.destination,
        tons=ln.tons,
        max_transit_days=ln.max_transit_days,
        services=ln.parsed_requirements,
        requirements_notes=ln.requirements_notes,
        status=ln.status,
        route=r.path if r else None,
        transit_days=r.total_transit_days if r else None,
        services_unmet=r.services_unmet if r else [],
        price_per_ton=p.price_per_ton if p else None,
        price_state="none" if p is None else "unclear" if p.unclear else "priced",
    )


def lane_detail(s: Session, ln: Lane) -> LaneDetailResponse:
    routes = routes_for(s, ln.id)
    prices = s.exec(
        select(PricingResponse)
        .join(PricingRequest, col(PricingResponse.pricing_request_id) == col(PricingRequest.id))
        .where(PricingRequest.lane_id == ln.id)
        .order_by(col(PricingResponse.id).desc())
    ).all()
    sel = next((r for r in routes if r.selected), None)
    return LaneDetailResponse(
        **ln.model_dump(
            include={
                "id",
                "seq",
                "lane_ref",
                "origin",
                "destination",
                "tons",
                "max_transit_days",
                "raw_requirements_text",
                "parsed_requirements",
                "requirements_notes",
                "requirements_method",
                "requirements_confidence",
                "keyword_services",
                "ambiguous_phrases",
                "status",
                "decline_reason",
            }
        ),
        selected_route=route_view(sel) if sel else None,
        candidate_routes=[route_view(r) for r in routes],
        prices=[PriceView(**p.model_dump(include=set(PriceView.model_fields))) for p in prices],
    )


def days_waiting(p: Proposal) -> int | None:
    """Calendar days since our last message to the shipper, while no reply has come in after it (§8.7, A9)."""
    last_sent, last_reply = aware(p.last_sent_at), aware(p.last_reply_at)
    if p.status != ProposalStatus.SENT or last_sent is None:
        return None
    if last_reply is not None and last_reply >= last_sent:
        return None
    return (datetime.now(UTC).date() - last_sent.date()).days


def proposal_view(s: Session, p: Proposal) -> ProposalResponse:
    lanes = []
    for pl in s.exec(select(ProposalLane).where(ProposalLane.proposal_id == p.id)).all():
        ln = one(s, Lane, pl.lane_id)
        r = s.get(RouteRow, pl.route_id) if pl.route_id else None
        lanes.append(
            {
                "lane_ref": ln.lane_ref,
                "origin": ln.origin,
                "destination": ln.destination,
                "route": r.path if r else None,
                "price_per_ton": pl.price_per_ton,
                "currency": pl.currency,
                "total_price": pl.total_price,
                "services_fulfilled": pl.services_fulfilled,
                "services_not_fulfilled": pl.services_not_fulfilled,
                "decline_reason": pl.decline_reason,
            }
        )
    m = s.exec(select(KickoffMeeting).where(KickoffMeeting.proposal_id == p.id)).first()
    return ProposalResponse(
        id=p.id,
        proposal_ref=p.proposal_ref,
        status=p.status,
        subject=p.subject,
        body=p.body,
        sent_at=aware(p.sent_at),
        last_sent_at=aware(p.last_sent_at),
        last_reply_at=aware(p.last_reply_at),
        days_waiting=days_waiting(p),
        decided_at=aware(p.decided_at),
        decision=p.decision,
        reason=p.reason,
        lanes=lanes,
        kickoff=KickoffView(id=m.id, scheduled_for=aware(m.scheduled_for), attendees=m.attendees, ics_ref=m.ics_ref)
        if m
        else None,
    )


def pricing_summary(s: Session, rfp_id: int) -> dict:
    priced, missing, unclear = pricing_status(s, rfp_id)
    sent = s.exec(
        select(PricingRequest).join(Lane, col(Lane.id) == col(PricingRequest.lane_id)).where(Lane.rfp_id == rfp_id)
    ).all()
    return {
        "requested": len(sent) > 0,
        "priced": len(priced),
        "missing": [ln.lane_ref for ln in missing],
        "unclear": [ln.lane_ref for ln in unclear],
        "followups": max((r.attempts - 1 for r in sent), default=0),
    }
