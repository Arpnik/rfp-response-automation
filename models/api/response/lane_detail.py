from typing import Any

from pydantic import BaseModel


class RouteView(BaseModel):
    id: int
    path: str
    legs: list[dict[str, Any]]
    total_transit_days: int
    services_met: list[str]
    services_unmet: list[str]
    within_max_transit: bool
    selected: bool
    rule_applied: str
    priority_setting: str
    max_legs_setting: int
    chosen_by: str


class PriceView(BaseModel):
    price_per_ton: float | None
    currency: str | None
    unclear: bool
    unclear_reason: str | None
    method: str
    confidence: float | None
    is_current: bool
    created_at: Any


class LaneDetailResponse(BaseModel):
    id: int
    seq: int
    lane_ref: str | None
    origin: str
    destination: str
    tons: float
    max_transit_days: int
    raw_requirements_text: str
    parsed_requirements: list[str]
    requirements_notes: str | None
    requirements_method: str | None
    requirements_confidence: float | None
    keyword_services: list[str] | None
    ambiguous_phrases: list[str]
    status: str
    decline_reason: str | None
    selected_route: RouteView | None
    candidate_routes: list[RouteView]
    prices: list[PriceView]
