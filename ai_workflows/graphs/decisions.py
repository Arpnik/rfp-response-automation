"""Record a human decision on a checkpoint (D3), then resume the paused thread."""

from typing import Any

from ai_workflows.graphs.runner import WorkflowRunner
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import now, one
from models.db.tables import Checkpoint, Rfp
from models.domain.enums import CheckpointStatus


class CheckpointError(ValueError):
    pass


def record_decision(
    checkpoint_id: int, status: CheckpointStatus, decision: dict[str, Any], reviewer: str, notes: str | None = None
) -> tuple[str, int]:
    """Store the decision on the checkpoint row. Returns (rfp_ref, checkpoint_id)."""
    if status == CheckpointStatus.PENDING:
        raise CheckpointError("A decision can't be 'pending'.")
    with session_scope() as s:
        cp = s.get(Checkpoint, checkpoint_id)
        if cp is None:
            raise CheckpointError(f"Checkpoint {checkpoint_id} not found.")
        if cp.status != CheckpointStatus.PENDING:
            raise CheckpointError(f"Checkpoint {checkpoint_id} was already decided ({cp.status}).")
        cp.status = status
        cp.decision = {**decision, **({"notes": notes} if notes else {})}
        cp.decided_by = reviewer
        cp.decided_at = now()
        cp.notes = notes
        rfp_ref = one(s, Rfp, cp.rfp_id).rfp_ref
    return rfp_ref, checkpoint_id


def decide(
    runner: WorkflowRunner,
    checkpoint_id: int,
    status: CheckpointStatus,
    decision: dict[str, Any],
    reviewer: str,
    notes: str | None = None,
) -> dict[str, Any]:
    rfp_ref, cp_id = record_decision(checkpoint_id, status, decision, reviewer, notes)
    return runner.resume_checkpoint(rfp_ref, cp_id)
