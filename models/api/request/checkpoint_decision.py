from typing import Any

from pydantic import BaseModel

from models.domain.enums import CheckpointStatus


class CheckpointDecisionRequest(BaseModel):
    status: CheckpointStatus  # approved | edited | rejected | skipped
    reviewer: str
    decision: dict[str, Any] = {}  # checkpoint-specific fields, e.g. {"action": "approve", "routes": {...}}
    notes: str | None = None
