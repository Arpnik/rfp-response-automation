from pydantic import BaseModel, Field

from models.domain.enums import RoutePriority


class RoutePrioritySettingRequest(BaseModel):
    priority: RoutePriority
    max_legs: int = Field(default=2, ge=1, le=4)
    changed_by: str
