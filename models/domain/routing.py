"""Routing domain objects: flights, lanes as the engine sees them, and routes."""

from pydantic import BaseModel, Field

from models.domain.enums import RoutePriority, Service


class Flight(BaseModel):
    origin: str
    destination: str
    transit_days: int
    services: frozenset[Service] = frozenset()
    table_id: int | None = None  # the transit-table upload (import job) this flight came from


class RouteLeg(BaseModel):
    origin: str
    destination: str
    transit_days: int
    services: list[Service]


class Route(BaseModel):
    legs: list[RouteLeg]
    total_transit_days: int
    services_met: list[Service] = Field(default_factory=list)
    services_unmet: list[Service] = Field(default_factory=list)
    within_max_transit: bool = True

    @property
    def airports(self) -> list[str]:
        return [self.legs[0].origin, *[leg.destination for leg in self.legs]] if self.legs else []

    @property
    def path(self) -> str:
        return " → ".join(self.airports)

    @property
    def feasible(self) -> bool:
        return self.within_max_transit and not self.services_unmet


class LaneRequest(BaseModel):
    origin: str
    destination: str
    max_transit_days: int
    required_services: list[Service] = Field(default_factory=list)


class RoutePlan(BaseModel):
    """The routing engine's output for one lane."""

    lane: LaneRequest
    candidates: list[Route]
    selected: Route | None
    feasible: bool
    infeasible_reason: str | None = None
    nearest_partial: list[Route] = Field(default_factory=list)
    rule_applied: str
    priority: RoutePriority
    max_legs: int
