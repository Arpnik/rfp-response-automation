"""LangGraph state for one RFP thread (design §7.1). The thread ID is the RFP reference (D4).

The state holds IDs and statuses only; full records live in the database so the UI and the
graph never disagree.
"""

from typing import Any

from pydantic import BaseModel, Field


class RfpWorkflowState(BaseModel):
    rfp_ref: str
    rfp_id: int
    shipper_id: int | None = None
    import_job_ids: list[int] = Field(default_factory=list)
    lane_statuses: dict[str, str] = Field(default_factory=dict)  # lane id (str) -> LaneStatus
    lane_refs: dict[str, str] = Field(default_factory=dict)  # lane id (str) -> lane ref
    selected_route_ids: dict[str, int] = Field(default_factory=dict)  # lane id -> route id
    pricing_response_ids: dict[str, int] = Field(default_factory=dict)  # lane id -> pricing_response id
    proposal_id: int | None = None
    proposal_ref: str | None = None
    current_checkpoint: str | None = None
    outgoing_message_ids: list[str] = Field(default_factory=list)
    incoming_message_ids: list[str] = Field(default_factory=list)
    pricing_followups: int = 0
    pending_shipper_email_id: int | None = None  # the reply currently being handled
    last_classification: dict[str, Any] | None = None
    outcome: str | None = None  # accepted | rejected | blocked | declined
    branch: str | None = None  # set by a node to pick the next conditional edge
    pending_pricing_email_id: int | None = None
