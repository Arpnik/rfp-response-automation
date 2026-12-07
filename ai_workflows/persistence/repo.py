"""Repository helpers shared by nodes, services, and the API. Every function takes an open Session."""

from datetime import UTC, datetime
from typing import Any, TypeVar

from sqlmodel import Session, SQLModel, col, select

from ai_workflows.tools.references.matching import KnownReference
from models.config.settings import get_settings
from models.config.user_settings import (
    AUTO_APPROVE_ROUTE_PLAN_KEY,
    DEFAULT_MAX_LEGS,
    DEFAULT_ROUTE_PRIORITY,
    MAX_LEGS_KEY,
    MAX_LEGS_LIMIT,
    ROUTE_PRIORITY_KEY,
    RoutingSettings,
)
from models.db.tables import (
    Checkpoint,
    EmailMessage,
    Flight,
    ImportJob,
    Lane,
    PricingRequest,
    PricingResponse,
    Proposal,
    Reference,
    Rfp,
    RouteRow,
    Shipper,
    ShipperAddress,
    UserSetting,
)
from models.domain.enums import (
    CheckpointStatus,
    EmailDirection,
    LaneStatus,
    ProposalStatus,
    ReferenceKind,
    RoutePriority,
    ShipperStatus,
)
from models.domain.routing import Flight as FlightDomain

M = TypeVar("M", bound=SQLModel)
T = TypeVar("T")


def need(value: T | None, what: str) -> T:
    """A value the workflow guarantees by this point (e.g. a state field set by an earlier node)."""
    if value is None:
        raise LookupError(f"{what} is missing")
    return value


def one(s: Session, model: type[M], ident: Any) -> M:
    """session.get for a row that must exist; raises LookupError instead of returning None."""
    row = s.get(model, ident)
    if row is None:
        raise LookupError(f"{model.__name__} {ident!r} not found")
    return row


def now() -> datetime:
    return datetime.now(UTC)


def aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ---------- settings ----------


def get_setting(s: Session, key: str) -> UserSetting | None:
    return s.exec(select(UserSetting).where(UserSetting.key == key).order_by(col(UserSetting.id).desc())).first()


def routing_settings(s: Session) -> RoutingSettings:
    p = get_setting(s, ROUTE_PRIORITY_KEY)
    m = get_setting(s, MAX_LEGS_KEY)
    a = get_setting(s, AUTO_APPROVE_ROUTE_PLAN_KEY)
    return RoutingSettings(
        priority=RoutePriority(p.value) if p else DEFAULT_ROUTE_PRIORITY,
        # Clamped, so a value saved under an older limit can't break routing.
        max_legs=min(max(int(m.value), 1), MAX_LEGS_LIMIT) if m else DEFAULT_MAX_LEGS,
        auto_approve_route_plan=a is not None and a.value == "true",
    )


def set_setting(s: Session, key: str, value: str, changed_by: str) -> UserSetting:
    row = UserSetting(key=key, value=value, changed_by=changed_by)
    s.add(row)
    s.flush()
    return row


# ---------- RFPs and lanes ----------


def rfp_by_ref(s: Session, rfp_ref: str) -> Rfp | None:
    return s.exec(select(Rfp).where(Rfp.rfp_ref == rfp_ref)).first()


def lanes_for(s: Session, rfp_id: int) -> list[Lane]:
    return list(s.exec(select(Lane).where(Lane.rfp_id == rfp_id).order_by(col(Lane.seq))).all())


def active_lanes(s: Session, rfp_id: int) -> list[Lane]:
    return [ln for ln in lanes_for(s, rfp_id) if ln.status != LaneStatus.DECLINED]


def selected_route(s: Session, lane_id: int) -> RouteRow | None:
    return s.exec(select(RouteRow).where(RouteRow.lane_id == lane_id, RouteRow.selected == True)).first()


def routes_for(s: Session, lane_id: int) -> list[RouteRow]:
    return list(s.exec(select(RouteRow).where(RouteRow.lane_id == lane_id).order_by(col(RouteRow.id))).all())


def _flight(r: Flight) -> FlightDomain:
    return FlightDomain(
        origin=r.origin,
        destination=r.destination,
        transit_days=r.transit_days,
        services=frozenset(r.services),
        table_id=r.import_job_id,
    )


def active_flights_by_table(s: Session) -> dict[int, list[FlightDomain]]:
    """Every valid transit-table upload's flights, keyed by import job id (the in-memory graph's input)."""
    out: dict[int, list[FlightDomain]] = {}
    for r in s.exec(select(Flight).where(Flight.active == True).order_by(col(Flight.id))).all():
        out.setdefault(r.import_job_id or 0, []).append(_flight(r))
    return out


def flights_of_table(s: Session, import_job_id: int) -> list[FlightDomain]:
    rows = s.exec(select(Flight).where(Flight.import_job_id == import_job_id).order_by(col(Flight.id))).all()
    return [_flight(r) for r in rows]


def set_table_active(s: Session, import_job_id: int, active: bool) -> tuple[int, str]:
    """Mark every flight of one upload valid or invalid. Returns (rows, file name)."""
    job = s.get(ImportJob, import_job_id)
    rows = s.exec(select(Flight).where(Flight.import_job_id == import_job_id)).all()
    if job is None or not rows:
        raise ValueError(f"Import #{import_job_id} is not a loaded transit table.")
    for r in rows:
        r.active = active
    return len(rows), job.file_name


def current_price(s: Session, lane_id: int) -> PricingResponse | None:
    return s.exec(
        select(PricingResponse)
        .join(PricingRequest, col(PricingResponse.pricing_request_id) == col(PricingRequest.id))
        .where(PricingRequest.lane_id == lane_id, PricingResponse.is_current == True)
        .order_by(col(PricingResponse.id).desc())
    ).first()


def pricing_request_for(s: Session, lane_id: int) -> PricingRequest | None:
    return s.exec(
        select(PricingRequest).where(PricingRequest.lane_id == lane_id).order_by(col(PricingRequest.id).desc())
    ).first()


def proposal_for(s: Session, rfp_id: int) -> Proposal | None:
    return s.exec(select(Proposal).where(Proposal.rfp_id == rfp_id).order_by(col(Proposal.id).desc())).first()


# ---------- shippers ----------


def shipper_for_address(s: Session, address: str) -> tuple[Shipper, ShipperAddress] | None:
    row = s.exec(select(ShipperAddress).where(ShipperAddress.email == address.lower())).first()
    if not row:
        return None
    return one(s, Shipper, row.shipper_id), row


def approved_address(s: Session, shipper_id: int, prefer: str | None = None) -> str | None:
    addrs = s.exec(
        select(ShipperAddress).where(
            ShipperAddress.shipper_id == shipper_id, col(ShipperAddress.match_source).in_(["approved", "linked"])
        )
    ).all()
    emails = [a.email for a in addrs]
    if prefer and prefer.lower() in emails:
        return prefer.lower()
    return emails[0] if emails else None


def blocked_senders(s: Session) -> set[str]:
    rows = s.exec(
        select(ShipperAddress.email)
        .join(Shipper, col(Shipper.id) == col(ShipperAddress.shipper_id))
        .where(Shipper.status == ShipperStatus.BLOCKED)
    ).all()
    return {r.lower() for r in rows}


# ---------- references ----------


def add_reference(
    s: Session,
    ref: str,
    kind: ReferenceKind,
    *,
    rfp_id: int | None = None,
    lane_id: int | None = None,
    proposal_id: int | None = None,
    expected_sender: str | None = None,
) -> Reference:
    row = s.exec(select(Reference).where(Reference.ref == ref)).first()
    if row is None:
        row = Reference(
            ref=ref, kind=kind, rfp_id=rfp_id, lane_id=lane_id, proposal_id=proposal_id, expected_sender=expected_sender
        )
        s.add(row)
    else:
        row.expected_sender = expected_sender
    s.flush()
    return row


def known_references(s: Session) -> dict[str, KnownReference]:
    pricing = get_settings().pricing_email.lower() or None
    priced_rfps = set(
        s.exec(select(Lane.rfp_id).join(PricingRequest, col(PricingRequest.lane_id) == col(Lane.id))).all()
    )
    out = {}
    for r in s.exec(select(Reference)).all():
        out[r.ref] = KnownReference(
            r.ref,
            ReferenceKind(r.kind),
            r.expected_sender,
            pricing_sender=pricing if r.kind == ReferenceKind.RFP and r.rfp_id in priced_rfps else None,
        )
    return out


def sent_message_refs(s: Session) -> dict[str, KnownReference]:
    known = known_references(s)
    rows = s.exec(
        select(EmailMessage).where(EmailMessage.direction == EmailDirection.OUTBOUND, EmailMessage.reference != None)
    ).all()
    return {m.message_id: known[m.reference] for m in rows if m.reference in known}


def open_proposals_by_sender(s: Session) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    rows = s.exec(
        select(Reference)
        .join(Proposal, col(Proposal.id) == col(Reference.proposal_id))
        .where(Reference.kind == ReferenceKind.PROPOSAL, Proposal.status == ProposalStatus.SENT)
    ).all()
    for r in rows:
        if r.expected_sender:
            out.setdefault(r.expected_sender.lower(), []).append(r.ref)
    return out


# ---------- checkpoints ----------


def get_or_create_checkpoint(s: Session, rfp_id: int, cp_type: str, payload: dict[str, Any]) -> Checkpoint:
    """Idempotent: a node that re-runs on resume finds its pending checkpoint instead of making a new one."""
    cp = open_checkpoint(s, rfp_id, cp_type)
    if cp is None:
        cp = Checkpoint(rfp_id=rfp_id, type=cp_type, payload=payload)
        s.add(cp)
        s.flush()
    return cp


def open_checkpoint(s: Session, rfp_id: int, cp_type: str) -> Checkpoint | None:
    """A checkpoint the graph hasn't consumed yet: pending, or decided and about to be read on resume."""
    return s.exec(
        select(Checkpoint).where(Checkpoint.rfp_id == rfp_id, Checkpoint.type == cp_type, Checkpoint.consumed == False)
    ).first()


def pending_checkpoints(s: Session, rfp_id: int) -> list[Checkpoint]:
    return list(
        s.exec(
            select(Checkpoint).where(Checkpoint.rfp_id == rfp_id, Checkpoint.status == CheckpointStatus.PENDING)
        ).all()
    )


# ---------- inbound email queue ----------


def next_queued_email(s: Session, rfp_ref: str, label: str) -> EmailMessage | None:
    """Oldest linked inbound email of this kind that the graph hasn't processed yet."""
    return s.exec(
        select(EmailMessage)
        .where(
            EmailMessage.thread_ref == rfp_ref,
            EmailMessage.direction == EmailDirection.INBOUND,
            EmailMessage.current_label == label,
            EmailMessage.processed == False,
        )
        .order_by(col(EmailMessage.id))
    ).first()
