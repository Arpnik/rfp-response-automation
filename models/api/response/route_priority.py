from datetime import datetime

from pydantic import BaseModel


class PriorityOption(BaseModel):
    value: str
    label: str
    enabled: bool


class RoutePrioritySettingResponse(BaseModel):
    priority: str
    max_legs: int
    options: list[PriorityOption]
    changed_by: str | None
    changed_at: datetime | None
    history: list[dict]
