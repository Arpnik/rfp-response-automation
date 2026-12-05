"""Canonical row models and field lists for file imports (design §6.1)."""

from pydantic import BaseModel, Field, field_validator

from models.domain.enums import ImportDataset, Service

CANONICAL_FIELDS: dict[ImportDataset, list[str]] = {
    ImportDataset.RFP_LANES: ["origin", "destination", "tons", "max_transit_days", "requirements_text"],
    ImportDataset.TRANSIT_TABLE: ["origin", "destination", "transit_days", "services"],
    ImportDataset.PRICING_REPLY: ["lane_reference", "price_per_ton", "currency"],
}

REQUIRED_FIELDS: dict[ImportDataset, list[str]] = {
    ImportDataset.RFP_LANES: ["origin", "destination", "tons", "max_transit_days"],
    ImportDataset.TRANSIT_TABLE: ["origin", "destination", "transit_days"],
    ImportDataset.PRICING_REPLY: ["lane_reference", "price_per_ton"],
}

FIELD_DESCRIPTIONS: dict[str, str] = {
    "origin": "origin airport (3-letter IATA code)",
    "destination": "destination airport (3-letter IATA code)",
    "tons": "tons of freight to ship",
    "max_transit_days": "maximum transit time in days",
    "requirements_text": "free-text special requirements or the shipper's note for the lane",
    "transit_days": "transit time of the flight in days",
    "services": "special services available on the flight, as a delimited list",
    "lane_reference": "lane reference code such as RFP-7Q2K-L03",
    "price_per_ton": "price per metric ton",
    "currency": "currency code such as USD",
}


def _airport(v: str) -> str:
    v = str(v).strip().upper()
    if len(v) != 3 or not v.isalpha():
        raise ValueError(f"airport code must be three letters, got {v!r}")
    return v


class LaneRow(BaseModel):
    source_row: int
    origin: str
    destination: str
    tons: float = Field(gt=0)
    max_transit_days: int = Field(gt=0)
    requirements_text: str = ""

    _o = field_validator("origin", "destination", mode="before")(_airport)


class TransitRow(BaseModel):
    source_row: int
    origin: str
    destination: str
    transit_days: int = Field(gt=0)
    services: list[Service] = Field(default_factory=list)

    _o = field_validator("origin", "destination", mode="before")(_airport)


class PricingRow(BaseModel):
    source_row: int
    lane_reference: str
    price_per_ton: float = Field(gt=0)
    currency: str = "USD"


class ValidationIssue(BaseModel):
    source_row: int
    field: str | None
    value: str | None
    reason: str
