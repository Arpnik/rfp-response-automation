from pydantic import BaseModel, Field

from models.config.user_settings import DEFAULT_MAX_LEGS, MAX_LEGS_LIMIT
from models.domain.enums import RoutePriority


class RoutePrioritySettingRequest(BaseModel):
    priority: RoutePriority
    max_legs: int = Field(default=DEFAULT_MAX_LEGS, ge=1, le=MAX_LEGS_LIMIT)
    # None leaves auto mode as it is (older clients don't send it).
    auto_approve_route_plan: bool | None = None
    changed_by: str
