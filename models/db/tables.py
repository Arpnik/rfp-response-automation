"""SQLModel tables (design §9). Each class is both the Pydantic schema and the table."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Column, DateTime, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


def _ts(nullable: bool = True, default: bool = False):
    kwargs: dict[str, Any] = {"sa_column": Column(DateTime(timezone=True), nullable=nullable)}
    if default:
        kwargs["default_factory"] = utcnow
    else:
        kwargs["default"] = None
    return Field(**kwargs)


def _json(default_factory=dict):
    return Field(default_factory=default_factory, sa_column=Column(JSON, nullable=False))


def _json_nullable():
    return Field(default=None, sa_column=Column(JSON, nullable=True))


def _text():
    return Field(default="", sa_column=Column(Text, nullable=False))


class UserSetting(SQLModel, table=True):
    __tablename__ = "user_setting"
    id: int = Field(default=None, primary_key=True)
    key: str = Field(index=True)
    value: str
    changed_by: str
    changed_at: datetime = _ts(nullable=False, default=True)


class ImportJob(SQLModel, table=True):
    __tablename__ = "import_job"
    id: int = Field(default=None, primary_key=True)
    dataset: str  # ImportDataset
    source: str  # ImportSource
    source_ref: str | None = None  # email message_id, or "upload"
    file_name: str
    file_hash: str = Field(index=True)
    stored_path: str
    sheet_name: str | None = None
    available_sheets: list[str] = _json(list)
    headers: list[str] = _json(list)
    sample_rows: list[list[Any]] = _json(list)
    mapping: dict[str, str | None] = _json(dict)  # source header -> canonical field
    mapping_methods: dict[str, str] = _json(dict)  # source header -> MappingMethod
    mapping_confidence: dict[str, float] = _json(dict)
    mapping_reasoning: dict[str, str] = _json(dict)
    threshold_used: float
    status: str  # ImportStatus
    row_count: int = 0
    valid_row_count: int = 0
    validation_errors: list[dict[str, Any]] = _json(list)
    rows: list[dict[str, Any]] = _json(list)  # normalized rows, each with source_row
    created_at: datetime = _ts(nullable=False, default=True)
    # Lanes read by Claude from text with no table (None for a table import): the text, and Claude's verdict
    # {"cannot_parse", "reason", "confidence", "auto_accepted"}.
    source_text: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    extraction: dict[str, Any] | None = _json_nullable()


class EmailMessage(SQLModel, table=True):
    __tablename__ = "email_message"
    id: int = Field(default=None, primary_key=True)
    message_id: str = Field(unique=True, index=True)
    in_reply_to: str | None = None
    references: str | None = None
    from_address: str = Field(index=True)
    from_name: str | None = None
    to_address: str
    subject: str = ""
    body_text: str = _text()
    body_html: str | None = Field(default=None, sa_column=Column(Text, nullable=True))  # outbound only
    raw_headers: dict[str, str] = _json(dict)
    raw_source_path: str | None = None
    received_at: datetime | None = _ts()
    sent_at: datetime | None = _ts()
    direction: str  # EmailDirection
    spf: str | None = None
    dkim: str | None = None
    dmarc: str | None = None
    spam_verdict: str | None = None
    current_label: str | None = Field(default=None, index=True)  # denormalized from current triage
    processed: bool = False
    thread_ref: str | None = Field(default=None, index=True)  # rfp_ref this email belongs to, once linked
    reference: str | None = Field(default=None, index=True)  # outbound: the reference it carries
    linked_refs: list[str] = _json(list)  # inbound: references it was matched to


class EmailAttachment(SQLModel, table=True):
    __tablename__ = "email_attachment"
    id: int = Field(default=None, primary_key=True)
    email_message_id: int = Field(foreign_key="email_message.id", index=True)
    file_name: str
    content_type: str | None = None
    file_hash: str
    stored_path: str
    import_job_id: int | None = Field(default=None, foreign_key="import_job.id")


class EmailTriageRow(SQLModel, table=True):
    __tablename__ = "email_triage"
    id: int = Field(default=None, primary_key=True)
    email_message_id: int = Field(foreign_key="email_message.id", index=True)
    label: str  # EmailLabel
    method: str  # TriageMethod
    rule: str | None = None
    confidence: float | None = None
    threshold_used: float
    reasoning: str = _text()
    evidence: list[dict[str, Any]] = _json(list)
    review_reason: str | None = None
    linked_reference: str | None = None
    decided_by: str
    is_current: bool = True
    created_at: datetime = _ts(nullable=False, default=True)


class ReviewItem(SQLModel, table=True):
    __tablename__ = "review_item"
    id: int = Field(default=None, primary_key=True)
    email_message_id: int | None = Field(default=None, foreign_key="email_message.id", index=True)
    import_job_id: int | None = Field(default=None, foreign_key="import_job.id")
    reason: str  # ReviewReason
    detail: str | None = None
    status: str = "open"
    resolved_label: str | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = _ts()
    created_at: datetime = _ts(nullable=False, default=True)


class Reference(SQLModel, table=True):
    __tablename__ = "reference"
    id: int = Field(default=None, primary_key=True)
    ref: str = Field(unique=True, index=True)
    kind: str  # ReferenceKind
    rfp_id: int | None = Field(default=None, foreign_key="rfp.id")
    lane_id: int | None = Field(default=None, foreign_key="lane.id")
    proposal_id: int | None = Field(default=None, foreign_key="proposal.id")
    expected_sender: str | None = None
    created_at: datetime = _ts(nullable=False, default=True)


class Shipper(SQLModel, table=True):
    __tablename__ = "shipper"
    id: int = Field(default=None, primary_key=True)
    name: str
    company: str | None = None
    status: str  # ShipperStatus
    approved_by: str | None = None
    approved_at: datetime | None = _ts()
    created_at: datetime = _ts(nullable=False, default=True)


class ShipperAddress(SQLModel, table=True):
    __tablename__ = "shipper_address"
    id: int = Field(default=None, primary_key=True)
    shipper_id: int = Field(foreign_key="shipper.id", index=True)
    email: str = Field(unique=True, index=True)
    match_source: str  # AddressMatchSource


class Rfp(SQLModel, table=True):
    __tablename__ = "rfp"
    id: int = Field(default=None, primary_key=True)
    rfp_ref: str = Field(unique=True, index=True)
    shipper_id: int | None = Field(default=None, foreign_key="shipper.id")
    sender_address: str
    sender_name: str | None = None
    subject: str = ""
    raw_text: str = _text()
    email_message_id: int | None = Field(default=None, foreign_key="email_message.id")
    import_job_id: int | None = Field(default=None, foreign_key="import_job.id")
    received_at: datetime = _ts(nullable=False, default=True)
    status: str  # RfpStatus
    current_checkpoint: str | None = None
    waiting_on: str | None = None  # human | pricing | shipper | None


class Lane(SQLModel, table=True):
    __tablename__ = "lane"
    id: int = Field(default=None, primary_key=True)
    rfp_id: int = Field(foreign_key="rfp.id", index=True)
    seq: int
    lane_ref: str = Field(unique=True, index=True)  # generated at ingest
    import_job_id: int | None = Field(default=None, foreign_key="import_job.id")
    source_row: int | None = None
    origin: str
    destination: str
    tons: float
    max_transit_days: int
    raw_requirements_text: str = _text()
    parsed_requirements: list[str] = _json(list)  # Service enum values
    requirements_notes: str | None = None  # free-text conditions from the LLM
    keyword_services: list[str] | None = _json_nullable()  # keyword-rule cross-check, when the rules decided
    requirements_method: str | None = None  # keyword | llm | human
    requirements_confidence: float | None = None
    ambiguous_phrases: list[str] = _json(list)
    status: str  # LaneStatus
    decline_reason: str | None = None


class Flight(SQLModel, table=True):
    __tablename__ = "flight"
    id: int = Field(default=None, primary_key=True)
    import_job_id: int | None = Field(default=None, foreign_key="import_job.id")
    source_row: int | None = None
    origin: str = Field(index=True)
    destination: str
    transit_days: int
    services: list[str] = _json(list)
    active: bool = True


class RouteRow(SQLModel, table=True):
    __tablename__ = "route"
    id: int = Field(default=None, primary_key=True)
    lane_id: int = Field(foreign_key="lane.id", index=True)
    total_transit_days: int
    legs: list[dict[str, Any]] = _json(list)
    path: str
    services_met: list[str] = _json(list)
    services_unmet: list[str] = _json(list)
    within_max_transit: bool = True
    selected: bool = False
    rule_applied: str
    priority_setting: str
    max_legs_setting: int
    chosen_by: str = "agent"  # agent | human


class PricingRequest(SQLModel, table=True):
    """One row per lane. One pricing email per RFP covers every lane, so lanes share message_id."""

    __tablename__ = "pricing_request"
    id: int = Field(default=None, primary_key=True)
    lane_id: int = Field(foreign_key="lane.id", index=True)
    sent_at: datetime | None = _ts()
    message_id: str | None = Field(default=None, index=True)
    body: str = _text()
    status: str = "sent"  # sent | answered | unclear | followed_up | escalated
    attempts: int = 1


class PricingResponse(SQLModel, table=True):
    __tablename__ = "pricing_response"
    id: int = Field(default=None, primary_key=True)
    pricing_request_id: int = Field(foreign_key="pricing_request.id", index=True)
    email_message_id: int | None = Field(default=None, foreign_key="email_message.id")
    price_per_ton: float | None = None
    currency: str | None = None
    unclear: bool = False
    unclear_reason: str | None = None
    raw_text: str = _text()
    method: str = "llm"  # table | llm | human
    confidence: float | None = None
    is_current: bool = True  # the latest price for a lane wins; earlier rows are kept for the audit trail
    created_at: datetime = _ts(nullable=False, default=True)


class Proposal(SQLModel, table=True):
    __tablename__ = "proposal"
    id: int = Field(default=None, primary_key=True)
    rfp_id: int = Field(foreign_key="rfp.id", index=True)
    proposal_ref: str = Field(unique=True, index=True)
    status: str  # ProposalStatus
    subject: str = ""
    body: str = _text()  # plain-text copy of body_html
    body_html: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    sent_at: datetime | None = _ts()
    last_sent_at: datetime | None = _ts()
    last_reply_at: datetime | None = _ts()
    message_id: str | None = None
    decided_at: datetime | None = _ts()
    decision: str | None = None
    reason: str | None = None
    decision_email_id: int | None = Field(default=None, foreign_key="email_message.id")
    created_at: datetime = _ts(nullable=False, default=True)


class ProposalLane(SQLModel, table=True):
    __tablename__ = "proposal_lane"
    __table_args__ = (UniqueConstraint("proposal_id", "lane_id"),)
    id: int = Field(default=None, primary_key=True)
    proposal_id: int = Field(foreign_key="proposal.id", index=True)
    lane_id: int = Field(foreign_key="lane.id")
    route_id: int | None = Field(default=None, foreign_key="route.id")
    price_per_ton: float | None = None
    currency: str = "USD"
    total_price: float | None = None
    services_fulfilled: list[str] = _json(list)
    services_not_fulfilled: list[str] = _json(list)
    decline_reason: str | None = None  # set for a lane the proposal declines (no route or price)


class KickoffMeeting(SQLModel, table=True):
    __tablename__ = "kickoff_meeting"
    id: int = Field(default=None, primary_key=True)
    proposal_id: int = Field(foreign_key="proposal.id", unique=True)
    scheduled_for: datetime = _ts(nullable=False)
    attendees: list[str] = _json(list)
    ics_ref: str
    created_at: datetime = _ts(nullable=False, default=True)


class Checkpoint(SQLModel, table=True):
    __tablename__ = "checkpoint"
    id: int = Field(default=None, primary_key=True)
    rfp_id: int = Field(foreign_key="rfp.id", index=True)
    type: str  # CheckpointType
    status: str = "pending"  # CheckpointStatus
    consumed: bool = False  # set once the graph has read the decision; a resumed node finds unconsumed rows
    payload: dict[str, Any] = _json(dict)  # what the reviewer sees
    decision: dict[str, Any] | None = _json_nullable()
    decided_by: str | None = None
    decided_at: datetime | None = _ts()
    notes: str | None = None
    created_at: datetime = _ts(nullable=False, default=True)


class AgentStepRow(SQLModel, table=True):
    __tablename__ = "agent_step"
    id: int = Field(default=None, primary_key=True)
    thread_ref: str | None = Field(default=None, index=True)  # rfp_ref, or "inbox"
    lane_ref: str | None = Field(default=None, index=True)
    email_message_id: int | None = Field(default=None, foreign_key="email_message.id")
    import_job_id: int | None = Field(default=None, foreign_key="import_job.id")
    node: str
    actor: str  # Actor
    action: str
    status: str  # StepStatus
    source_ref: str  # never empty: email, span, file+column, table row, or human decision
    input_snapshot: dict[str, Any] | None = _json_nullable()
    reasoning: str = _text()
    evidence: list[dict[str, Any]] = _json(list)
    confidence: float | None = None
    threshold: float | None = None
    model: str | None = None
    model_params: dict[str, Any] | None = _json_nullable()
    prompt_version: str | None = None
    output: dict[str, Any] | None = _json_nullable()
    langfuse_trace_id: str | None = None
    created_at: datetime = _ts(nullable=False, default=True)
