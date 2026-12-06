from pydantic import BaseModel, Field

from models.domain.enums import RoutePriority


class RoutePrioritySettingRequest(BaseModel):
    priority: RoutePriority
    max_legs: int = Field(default=2, ge=1, le=4)
    # None leaves auto mode as it is (older clients don't send it).
    auto_approve_route_plan: bool | None = None
    changed_by: str
