"""Output classes for LlamaIndex structured calls (design §7.2). Every class extends LlmDecision."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from models.domain.enums import Service, ShipperIntent
from models.llm.base import LlmDecision


class ColumnMapping(LlmDecision):
    source_header: str = Field(description="The header exactly as it appears in the file.")
    canonical_field: str | None = Field(
        description="The canonical field this header maps to, from the allowed list, or null if none fits."
    )
    sample_values_used: list[str] = Field(default_factory=list, description="Sample values you relied on.")


class ColumnMappingBatch(BaseModel):
    """One LLM call maps every unmatched header of a file."""

    mappings: list[ColumnMapping]


class EmailTriage(LlmDecision):
    label: Literal["rfp_candidate", "pricing_reply", "shipper_reply", "other"] = Field(
        description="What kind of email this is."
    )


class RequirementExtraction(LlmDecision):
    lane_reference: str = Field(description="The lane reference given in the input, copied exactly.")
    required_services: list[Service] = Field(
        description="Every service the shipper clearly requires on this lane, from the fixed list only. A lane often "
        "needs several (e.g. DANGEROUS_GOODS and OVERSIZED_CARGO): list each once. Empty if none is clearly required."
    )
    possible_services: list[Service] = Field(
        default_factory=list,
        description="Services a hedged or ambiguous phrase might mean (e.g. 'cool if possible' -> "
        "TEMPERATURE_CONTROLLED_2_8C). Not in required_services; a person decides. Empty if nothing is unclear.",
    )
    notes: str | None = Field(
        description="Free-text conditions that the services list does not capture (scope such as 'on every leg' "
        "or 'including connections', temperature ranges, confirmations asked for). Null if none."
    )
    ambiguous_phrases: list[str] = Field(
        default_factory=list,
        description="Exact phrases whose meaning for services is unclear. Empty if everything is clear.",
    )

    @field_validator("required_services", "possible_services")
    @classmethod
    def _unique(cls, v: list[Service]) -> list[Service]:
        return list(dict.fromkeys(v))

    @model_validator(mode="after")
    def _not_both(self) -> "RequirementExtraction":
        self.possible_services = [s for s in self.possible_services if s not in self.required_services]
        return self


class RequirementExtractionBatch(BaseModel):
    """One LLM call parses a batch of lanes (about 20)."""

    lanes: list[RequirementExtraction]


class PricedLane(BaseModel):
    lane_reference: str | None = Field(
        description="The lane reference code, e.g. RFP-7Q2K-L03: as written in the reply, or the listed lane whose "
        "origin and destination the price names. Null only if no single listed lane matches."
    )
    price_per_ton: float | None = Field(description="Price per metric ton as a number, or null if not stated.")
    currency: str | None = Field(description="ISO currency code such as USD, or null if not stated.")
    unclear: bool = Field(
        description="True if the price, unit, or currency is ambiguous (e.g. per kg, per pallet, a range)."
    )
    unclear_reason: str | None = Field(default=None, description="Why the price is unclear, if it is.")


class PricingReplyExtraction(LlmDecision):
    lanes: list[PricedLane]
    cannot_parse: bool = Field(
        default=False,
        description="True if the reply clearly gives prices but you cannot read them reliably (garbled text, "
        "a layout you can't follow, prices you can't tie to lanes). A person will read the email instead.",
    )
    cannot_parse_reason: str | None = Field(default=None, description="Why the prices can't be read, if so.")


class ExtractedLane(BaseModel):
    origin: str | None = Field(description="Origin airport as a 3-letter IATA code (e.g. MEX), or null if unclear.")
    destination: str | None = Field(description="Destination airport as a 3-letter IATA code, or null if unclear.")
    tons: float | None = Field(description="Tons of freight for this lane, or null if not stated.")
    max_transit_days: int | None = Field(description="Maximum transit time in days, or null if not stated.")
    requirements_text: str | None = Field(
        description="The shipper's words about special handling that apply to this lane (including any that apply "
        "to all lanes), copied as written; null if none."
    )


class LaneTextExtraction(LlmDecision):
    """RFP lanes read from text with no table (an email body or a written request)."""

    lanes: list[ExtractedLane]
    cannot_parse: bool = Field(
        description="True if you cannot read the lanes from this text: no origin/destination pairs, unreadable "
        "text, or not a freight request. A person will enter the lanes instead."
    )
    cannot_parse_reason: str | None = Field(default=None, description="Why the lanes can't be read, if so.")


class QuoteLaneSummary(BaseModel):
    lane_reference: str
    route: str = Field(description="Sequence of airports, e.g. 'FRA → JFK → MEX'.")
    services_fulfilled: list[str]
    services_not_fulfilled: list[str]
    price_per_ton: float | None
    currency: str


class QuoteDraft(LlmDecision):
    subject: str
    body: str = Field(description="Full plain-text email body.")
    lane_summaries: list[QuoteLaneSummary]


class ShipperReplyClassification(LlmDecision):
    intent: ShipperIntent
    proposal_reference: str | None = Field(
        description="The proposal reference the shipper wrote in the reply, in any form (e.g. 'PRP - 3DP4'), "
        "normalized as PRP-XXXX; null if they wrote none. Never filled in from the proposal itself."
    )
    reason: str | None = Field(
        description="The shipper's stated reason for the decision, quoted or closely paraphrased; null if none."
    )
    question: str | None = Field(default=None, description="The shipper's question, if intent is question.")
    proposed_kickoff_time: str | None = Field(
        default=None,
        description="If the shipper proposes a kickoff meeting time, that time in ISO 8601 (UTC if no zone is "
        "given), else null.",
    )


class ContactExtraction(LlmDecision):
    sender_name: str | None = Field(description="Sender's name from the From header or the signature, or null.")
    company_name: str | None = Field(default=None, description="Sender's company, if stated.")


class EmailDraft(LlmDecision):
    """Clarification requests and answers to shipper questions."""

    subject: str
    body: str
