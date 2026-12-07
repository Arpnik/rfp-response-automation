"""User settings edited in the UI and stored in the user_setting table (design §3)."""

from pydantic import BaseModel, Field

from models.domain.enums import RoutePriority

ROUTE_PRIORITY_KEY = "route_priority"
MAX_LEGS_KEY = "route_max_legs"
AUTO_APPROVE_ROUTE_PLAN_KEY = "auto_approve_route_plan"

DEFAULT_ROUTE_PRIORITY = RoutePriority.FEWEST_LEGS_THEN_TRANSIT
DEFAULT_MAX_LEGS = 2  # A2; editable in the UI
MAX_LEGS_LIMIT = 15  # the most legs a user can allow; the router stays fast up to here (see routing/engine.py)


class RoutingSettings(BaseModel):
    priority: RoutePriority = DEFAULT_ROUTE_PRIORITY
    max_legs: int = Field(default=DEFAULT_MAX_LEGS, ge=1, le=MAX_LEGS_LIMIT)
    # Auto mode: skip route plan approval (CP1) when every lane got a route meeting all its services and its
    # deadline. Anything uncertain, and every email to the shipper, still waits for a person.
    auto_approve_route_plan: bool = False


ROUTE_PRIORITY_LABELS: dict[RoutePriority, str] = {
    RoutePriority.FEWEST_LEGS_THEN_TRANSIT: "Fewest legs, then shortest total transit time",
    RoutePriority.TRANSIT_THEN_FEWEST_LEGS: "Shortest total transit time, then fewest legs",
    RoutePriority.LOWEST_COST: "Lowest cost (disabled until cost data is imported)",
}
