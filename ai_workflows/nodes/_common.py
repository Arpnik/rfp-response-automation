"""Helpers shared by nodes: human checkpoints (D3) and waiting for email.

LangGraph re-runs an interrupted node from the start when it resumes, so everything before
interrupt() here is idempotent.
"""

from typing import Any

from langgraph.types import interrupt

from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import get_or_create_checkpoint, next_queued_email, one, open_checkpoint
from models.db.tables import Checkpoint, EmailMessage, Rfp
from models.domain.enums import CheckpointStatus, StepStatus
from models.workflow.state import RfpWorkflowState

HUMAN_ACTION = {
    "column_mapping_review": "Confirm or correct the column mapping",
    "shipper_review": "Approve, link, or block the new sender",
    "requirement_confirmation": "Confirm the services for ambiguous lanes",
    "lane_override": "Decline infeasible lanes or accept a partial route",
    "route_plan_approval": "CHECKPOINT 1: approve the route plan",
    "pricing_review": "Enter or confirm prices for missing or unclear lanes",
    "quote_approval": "CHECKPOINT 2: approve the quote email",
    "clarification_approval": "Approve the clarification email to the shipper",
    "answer_shipper": "Answer the shipper's question",
    "kickoff_approval": "Approve the kickoff meeting time and invite",
    "transit_table_required": "Upload the transit table on the Imports page",
}


def set_rfp(rfp_id: int, **fields: Any) -> None:
    with session_scope() as s:
        rfp = one(s, Rfp, rfp_id)
        for k, v in fields.items():
            setattr(rfp, k, v)


def resuming(state: RfpWorkflowState, cp_type: str) -> dict[str, Any] | None:
    """If this checkpoint exists and hasn't been consumed, the node is resuming: return its payload."""
    with session_scope() as s:
        cp = open_checkpoint(s, state.rfp_id, cp_type)
        return dict(cp.payload) if cp else None


def consume_if_open(state: RfpWorkflowState, cp_type: str) -> None:
    """Close a checkpoint whose condition was satisfied without the node reading it (e.g. upload done)."""
    with session_scope() as s:
        cp = open_checkpoint(s, state.rfp_id, cp_type)
        if cp is not None and cp.status != CheckpointStatus.PENDING:
            cp.consumed = True
            rfp = one(s, Rfp, state.rfp_id)
            rfp.current_checkpoint = None
            rfp.waiting_on = None


def wait_for_human(
    state: RfpWorkflowState,
    cp_type: str,
    payload: dict[str, Any],
    *,
    node: str,
    reasoning: str,
    lane_ref: str | None = None,
) -> dict[str, Any]:
    """Create (once) a checkpoint, pause the graph until a decision is recorded, and return the decision."""
    with session_scope() as s:
        existing = open_checkpoint(s, state.rfp_id, cp_type)
        cp = existing or get_or_create_checkpoint(s, state.rfp_id, cp_type, payload)
        cp_id, status = cp.id, cp.status
        if status == CheckpointStatus.PENDING:
            rfp = one(s, Rfp, state.rfp_id)
            rfp.current_checkpoint = cp_type
            rfp.waiting_on = "human"
    if existing is None:
        record_step(
            node,
            f"checkpoint:{cp_type}",
            status=StepStatus.WAITING_FOR_HUMAN,
            source_ref=f"checkpoint:{cp_id}",
            thread_ref=state.rfp_ref,
            lane_ref=lane_ref,
            reasoning=f"Waiting for a human: {HUMAN_ACTION.get(cp_type, cp_type)}. {reasoning}".strip(),
            output={"checkpoint_id": cp_id, "type": cp_type},
        )
    if status == CheckpointStatus.PENDING:
        interrupt({"checkpoint_id": cp_id, "type": cp_type})
    with session_scope() as s:
        cp = one(s, Checkpoint, cp_id)
        if cp.status == CheckpointStatus.PENDING:
            raise RuntimeError(f"Checkpoint {cp_id} resumed without a recorded decision (D3).")
        cp.consumed = True
        rfp = one(s, Rfp, state.rfp_id)
        rfp.current_checkpoint = None
        rfp.waiting_on = None
        decision = dict(cp.decision or {})
        decision["_status"] = cp.status
        decision["_decided_by"] = cp.decided_by
        decision["_checkpoint_id"] = cp_id
    return decision


def wait_for_email(
    state: RfpWorkflowState, label: str, *, node: str, waiting_on: str, status: str, reasoning: str
) -> tuple[EmailMessage | None, Any]:
    """Return the next queued email of this kind, or pause until the poller (or a human action) resumes.

    Returns (email, None) when an email is available, or (None, command) when resumed with a command
    such as {"action": "send_followup"}.
    """
    first_wait = True
    while True:
        with session_scope() as s:
            email = next_queued_email(s, state.rfp_ref, label)
            rfp = one(s, Rfp, state.rfp_id)
            if email is not None:
                rfp.waiting_on = None
                return email, None
            already_waiting = rfp.waiting_on == waiting_on
            rfp.waiting_on = waiting_on
            rfp.status = status
        if first_wait and not already_waiting:
            record_step(
                node,
                "wait",
                status=StepStatus.WAITING_FOR_REPLY,
                source_ref=f"rfp:{state.rfp_ref}",
                thread_ref=state.rfp_ref,
                reasoning=reasoning,
            )
        first_wait = False
        cmd = interrupt({"waiting": label})
        if isinstance(cmd, dict) and cmd.get("action"):
            with session_scope() as s:
                one(s, Rfp, state.rfp_id).waiting_on = None
            return None, cmd


def mark_processed(email_id: int) -> None:
    with session_scope() as s:
        one(s, EmailMessage, email_id).processed = True
