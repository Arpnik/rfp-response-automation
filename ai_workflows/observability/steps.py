"""Record an agent step: agent_step row (D5), live event (§4.4), and Langfuse span (§7.3)."""

from typing import Any

from ai_workflows.observability import events
from ai_workflows.observability.langfuse_client import current_trace_id, emit_span
from ai_workflows.persistence.db import session_scope
from models.db.tables import AgentStepRow
from models.domain.enums import Actor, StepStatus
from models.events.agent_step import AgentStep


def record_step(
    node: str,
    action: str,
    *,
    source_ref: str,
    reasoning: str,
    actor: Actor = Actor.AGENT,
    status: StepStatus = StepStatus.DONE,
    thread_ref: str | None = None,
    lane_ref: str | None = None,
    email_message_id: int | None = None,
    import_job_id: int | None = None,
    input_snapshot: dict[str, Any] | None = None,
    evidence: list[dict[str, Any]] | None = None,
    confidence: float | None = None,
    threshold: float | None = None,
    model: str | None = None,
    model_params: dict[str, Any] | None = None,
    prompt_version: str | None = None,
    output: dict[str, Any] | None = None,
) -> AgentStep:
    step = AgentStep(
        thread_ref=thread_ref,
        lane_ref=lane_ref,
        email_message_id=email_message_id,
        import_job_id=import_job_id,
        node=node,
        actor=actor,
        action=action,
        status=status,
        source_ref=source_ref or "unknown",
        input_snapshot=input_snapshot,
        reasoning=reasoning or "(no reasoning given)",
        evidence=evidence or [],
        confidence=confidence,
        threshold=threshold,
        model=model,
        model_params=model_params,
        prompt_version=prompt_version,
        output=output,
        langfuse_trace_id=current_trace_id(),
    )
    with session_scope() as s:
        row = AgentStepRow(**step.model_dump(exclude={"id", "created_at"}, mode="json"))
        s.add(row)
        s.flush()
        step.id = row.id
        step.created_at = row.created_at
    payload = step.model_dump(mode="json")
    events.publish(
        f"rfp:{thread_ref}" if thread_ref and thread_ref != "inbox" else "inbox",
        {"type": "agent_step", "step": payload},
    )
    if model is None:  # LLM generations are emitted by the LLM layer with token counts
        emit_span(
            f"{node}.{action}",
            input=input_snapshot,
            output=output,
            metadata={
                "actor": actor,
                "status": status,
                "source_ref": source_ref,
                "lane_ref": lane_ref,
                "reasoning": reasoning,
                "confidence": confidence,
                "threshold": threshold,
            },
            level="ERROR" if status == StepStatus.ERROR else "DEFAULT",
        )
    return step
