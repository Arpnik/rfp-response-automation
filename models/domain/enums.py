"""Enumerations shared across the app. Values are stored in the database as strings."""

from enum import StrEnum


class Service(StrEnum):
    """Fixed list of special services (design §7.2)."""

    FRAGILE_HANDLING = "FRAGILE_HANDLING"
    DANGEROUS_GOODS = "DANGEROUS_GOODS"
    HIGH_VALUE_SECURITY = "HIGH_VALUE_SECURITY"
    OVERSIZED_CARGO = "OVERSIZED_CARGO"
    TEMPERATURE_CONTROLLED_2_8C = "TEMPERATURE_CONTROLLED_2_8C"
    STANDARD_GENERAL_CARGO = "STANDARD_GENERAL_CARGO"


SERVICE_LABELS: dict[Service, str] = {
    Service.FRAGILE_HANDLING: "Fragile handling",
    Service.DANGEROUS_GOODS: "Dangerous goods",
    Service.HIGH_VALUE_SECURITY: "High-value security",
    Service.OVERSIZED_CARGO: "Oversized cargo",
    Service.TEMPERATURE_CONTROLLED_2_8C: "Temperature controlled (2-8 C)",
    Service.STANDARD_GENERAL_CARGO: "Standard general cargo",
}


class RoutePriority(StrEnum):
    FEWEST_LEGS_THEN_TRANSIT = "fewest_legs_then_transit"
    TRANSIT_THEN_FEWEST_LEGS = "transit_then_fewest_legs"
    LOWEST_COST = "lowest_cost"  # disabled until cost data is imported (A5)


class EmailLabel(StrEnum):
    RFP = "rfp"
    PRICING_REPLY = "pricing_reply"
    SHIPPER_REPLY = "shipper_reply"
    OTHER = "other"
    NEEDS_REVIEW = "needs_review"


class TriageMethod(StrEnum):
    DETERMINISTIC = "deterministic"
    LLM = "llm"
    HUMAN = "human"


class ReviewReason(StrEnum):
    LOW_CONFIDENCE = "low_confidence"
    NO_REFERENCE = "no_reference"
    REFERENCE_SENDER_MISMATCH = "reference_sender_mismatch"
    MULTIPLE_REFERENCES = "multiple_references"
    UNKNOWN_SENDER = "unknown_sender"
    CLARIFICATION_NEEDED = "clarification_needed"
    MAPPING_UNCLEAR = "mapping_unclear"
    LLM_FAILED = "llm_failed"
    UNKNOWN_REFERENCE = "unknown_reference"
    ATTACHMENT_TOO_LARGE = "attachment_too_large"


class ReviewStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class ReferenceKind(StrEnum):
    RFP = "rfp"
    LANE = "lane"
    PROPOSAL = "proposal"


class ShipperStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    ACTIVE = "active"
    BLOCKED = "blocked"


class AddressMatchSource(StrEnum):
    APPROVED = "approved"
    LINKED = "linked"
    SUGGESTED = "suggested"


class RfpStatus(StrEnum):
    RECEIVED = "received"
    PENDING_REVIEW = "pending_review"
    IN_PROGRESS = "in_progress"
    AWAITING_PRICING = "awaiting_pricing"
    AWAITING_SHIPPER = "awaiting_shipper"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    BLOCKED = "blocked"
    CLOSED = "closed"


class LaneStatus(StrEnum):
    PARSED = "parsed"
    INFEASIBLE = "infeasible"
    ROUTED = "routed"
    DECLINED = "declined"
    PRICED = "priced"
    QUOTED = "quoted"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ProposalStatus(StrEnum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    SENT = "sent"
    ACCEPTED = "accepted"
    ACCEPTED_NOT_STORED = "accepted_not_stored"
    REJECTED = "rejected"


class ShipperIntent(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    QUESTION = "question"
    OTHER = "other"


class CheckpointType(StrEnum):
    COLUMN_MAPPING_REVIEW = "column_mapping_review"
    SHIPPER_REVIEW = "shipper_review"
    REQUIREMENT_CONFIRMATION = "requirement_confirmation"
    LANE_OVERRIDE = "lane_override"
    ROUTE_PLAN_APPROVAL = "route_plan_approval"
    PRICING_REVIEW = "pricing_review"
    QUOTE_APPROVAL = "quote_approval"
    CLARIFICATION_APPROVAL = "clarification_approval"
    ANSWER_SHIPPER = "answer_shipper"
    KICKOFF_APPROVAL = "kickoff_approval"
    TRANSIT_TABLE_REQUIRED = "transit_table_required"  # no transit table uploaded yet; resumes on upload


class CheckpointStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    EDITED = "edited"
    REJECTED = "rejected"
    SKIPPED = "skipped"


class Actor(StrEnum):
    AGENT = "agent"
    HUMAN = "human"
    SYSTEM = "system"


class StepStatus(StrEnum):
    RUNNING = "running"
    WAITING_FOR_HUMAN = "waiting_for_human"
    WAITING_FOR_REPLY = "waiting_for_reply"
    DONE = "done"
    ERROR = "error"


class ImportSource(StrEnum):
    UPLOAD = "upload"
    EMAIL_ATTACHMENT = "email_attachment"
    TRANSIT_TABLE = "transit_table"


class ImportDataset(StrEnum):
    RFP_LANES = "rfp_lanes"
    TRANSIT_TABLE = "transit_table"
    PRICING_REPLY = "pricing_reply"


class ImportStatus(StrEnum):
    NEEDS_SHEET = "needs_sheet"
    NEEDS_MAPPING_REVIEW = "needs_mapping_review"
    MAPPED = "mapped"
    REJECTED = "rejected"


class MappingMethod(StrEnum):
    EXACT = "exact"
    ALIAS = "alias"
    LLM = "llm"
    HUMAN = "human"


class EmailDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class AuthResult(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    SOFTFAIL = "softfail"
    NEUTRAL = "neutral"
    NONE = "none"
    MISSING = "missing"
