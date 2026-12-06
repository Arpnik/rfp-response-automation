from datetime import datetime

from pydantic import BaseModel


class PriorityOption(BaseModel):
    value: str
    label: str
    enabled: bool


class RoutePrioritySettingResponse(BaseModel):
    priority: str
    max_legs: int
    auto_approve_route_plan: bool
    options: list[PriorityOption]
    changed_by: str | None
    changed_at: datetime | None
    history: list[dict]
