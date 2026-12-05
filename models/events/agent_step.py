"""AgentStep: one row of the audit trail and the Agent Orchestration panel (design D5, §13)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from models.domain.enums import Actor, StepStatus


class AgentStep(BaseModel):
    id: int | None = None
    thread_ref: str | None = None
    lane_ref: str | None = None
    email_message_id: int | None = None
    import_job_id: int | None = None
    node: str
    actor: Actor
    action: str
    status: StepStatus
    source_ref: str = Field(min_length=1)
    input_snapshot: dict[str, Any] | None = None
    reasoning: str = Field(min_length=1)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    confidence: float | None = None
    threshold: float | None = None
    model: str | None = None
    model_params: dict[str, Any] | None = None
    prompt_version: str | None = None
    output: dict[str, Any] | None = None
    langfuse_trace_id: str | None = None
    created_at: datetime | None = None


class InboxChange(BaseModel):
    email_message_id: int
    message_id: str
    label: str | None
    change: str  # received | triaged | relabeled | processed
