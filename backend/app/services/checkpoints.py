"""Use cases around checkpoints: decide_checkpoint and the resumes triggered by imports (design §5 services)."""

from typing import Any

from sqlmodel import Session, select

from ai_workflows.graphs.decisions import CheckpointError, record_decision
from ai_workflows.nodes._pricing import price_problem
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import one
from backend.app.services import runtime
from models.db.tables import Checkpoint, Lane, Rfp
from models.domain.enums import Actor, CheckpointStatus, CheckpointType


class InvalidDecisionError(ValueError):
    """The decision can't be recorded as given (for example a price of 0 or below)."""


def manual_price_problems(s: Session, cp_type: str, decision: dict[str, Any]) -> list[str]:
    """Prices a person typed at pricing review or quote approval: each must be a number above 0."""
    prices = decision.get("prices") or {}
    if cp_type == CheckpointType.PRICING_REVIEW:
        values = {lane: (p or {}).get("price_per_ton") for lane, p in prices.items()}
    elif cp_type == CheckpointType.QUOTE_APPROVAL:
        values = dict(prices)
    else:
        return []
    out = []
    for lane_id, v in values.items():
        if problem := price_problem(v):
            lane = s.get(Lane, int(lane_id)) if str(lane_id).isdigit() else None
            out.append(f"{lane.lane_ref if lane else f'Lane {lane_id}'}: {problem}")
    return out


def decide_checkpoint(
    rfp_ref: str,
    checkpoint_id: int,
    status: CheckpointStatus,
    decision: dict[str, Any],
    reviewer: str,
    notes: str | None,
) -> None:
    with session_scope() as s:
        cp = s.get(Checkpoint, checkpoint_id)
        rfp = s.exec(select(Rfp).where(Rfp.rfp_ref == rfp_ref)).first()
        if cp is None or rfp is None or cp.rfp_id != rfp.id:
            raise CheckpointError("Checkpoint does not belong to this RFP.")
        if problems := manual_price_problems(s, cp.type, decision):
            raise InvalidDecisionError("Invalid price(s): " + " ".join(problems))
    record_decision(checkpoint_id, status, decision, reviewer, notes)
    record_step(
        "api",
        f"decision:{status}",
        actor=Actor.HUMAN,
        source_ref=f"human:{reviewer}",
        thread_ref=rfp_ref,
        reasoning=notes or f"{reviewer} recorded '{status}' on checkpoint {checkpoint_id}.",
        output={"checkpoint_id": checkpoint_id, "decision": decision},
    )
    runtime.submit(runtime.runner().resume_checkpoint, rfp_ref, checkpoint_id)


def resume_mapping_checkpoints(import_id: int, reviewer: str, rejected: bool) -> None:
    """An RFP or pricing import waiting at column_mapping_review resumes once the mapping is decided."""
    with session_scope() as s:
        cps = [
            cp
            for cp in s.exec(
                select(Checkpoint).where(
                    Checkpoint.type == CheckpointType.COLUMN_MAPPING_REVIEW,
                    Checkpoint.status == CheckpointStatus.PENDING,
                )
            ).all()
            if cp.payload.get("import_job_id") == import_id
        ]
        targets = [(cp.id, one(s, Rfp, cp.rfp_id).rfp_ref) for cp in cps]
    for cp_id, rfp_ref in targets:
        record_decision(
            cp_id,
            CheckpointStatus.REJECTED if rejected else CheckpointStatus.APPROVED,
            {"import_job_id": import_id, "reject": rejected},
            reviewer,
        )
        runtime.runner().resume_checkpoint(rfp_ref, cp_id)


def resume_transit_waiters(import_id: int) -> None:
    with session_scope() as s:
        targets = [
            (cp.id, one(s, Rfp, cp.rfp_id).rfp_ref)
            for cp in s.exec(
                select(Checkpoint).where(
                    Checkpoint.type == CheckpointType.TRANSIT_TABLE_REQUIRED,
                    Checkpoint.status == CheckpointStatus.PENDING,
                )
            ).all()
        ]
    for cp_id, rfp_ref in targets:
        record_decision(cp_id, CheckpointStatus.APPROVED, {"uploaded_import_id": import_id}, "system")
        runtime.submit(runtime.runner().resume_checkpoint, rfp_ref, cp_id)
