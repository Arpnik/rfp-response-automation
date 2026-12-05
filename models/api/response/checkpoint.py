from datetime import datetime
from typing import Any

from pydantic import BaseModel


class CheckpointResponse(BaseModel):
    id: int
    rfp_ref: str
    type: str
    status: str
    payload: dict[str, Any]
    decision: dict[str, Any] | None
    decided_by: str | None
    decided_at: datetime | None
    notes: str | None
    created_at: datetime
    human_action: str
