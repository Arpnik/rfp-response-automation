"""Collect what build_progress needs for one RFP: steps, pending checkpoints, thread status, summaries."""

from functools import lru_cache

from sqlmodel import Session, col, select

from ai_workflows.graphs.progress import PendingCheckpoint, ProgressInput, StepInfo, build_progress
from ai_workflows.nodes._common import HUMAN_ACTION
from ai_workflows.nodes._pricing import pricing_status
from ai_workflows.persistence.repo import aware, lanes_for, pending_checkpoints, proposal_for
from backend.app.services import runtime
from backend.app.services.views import days_waiting
from models.api.response.rfp_progress import RfpProgressResponse
from models.db.tables import AgentStepRow, KickoffMeeting, Rfp, Shipper
from models.domain.enums import LaneStatus


@lru_cache
def _graph_edges() -> list[tuple[str, str, str | None]]:
    g = runtime.runner().graph.get_graph()
    return [(e.source, e.target, e.data if isinstance(e.data, str) else None) for e in g.edges]


def _summaries(s: Session, rfp: Rfp) -> dict[str, str]:
    lanes = lanes_for(s, rfp.id)
    n = len(lanes)
    by_status = {st: sum(1 for ln in lanes if ln.status == st) for st in LaneStatus}
    out: dict[str, str] = {"intake": f"{n} lane{'s' if n != 1 else ''} imported"}
    if rfp.shipper_id:
        sh = s.get(Shipper, rfp.shipper_id)
        out["shipper"] = f"{sh.name} ({sh.status})" if sh else rfp.sender_address
    else:
        out["shipper"] = f"New sender {rfp.sender_address}"
    parsed = sum(1 for ln in lanes if ln.requirements_method)
    if parsed:
        out["requirements"] = f"Services set for {parsed}/{n} lanes"
    routed = n - by_status[LaneStatus.PARSED] - by_status[LaneStatus.INFEASIBLE]
    if routed or by_status[LaneStatus.INFEASIBLE]:
        parts = [f"{routed}/{n} routed"]
        if by_status[LaneStatus.INFEASIBLE]:
            parts.append(f"{by_status[LaneStatus.INFEASIBLE]} infeasible")
        if by_status[LaneStatus.DECLINED]:
            parts.append(f"{by_status[LaneStatus.DECLINED]} declined")
        out["routing"] = ", ".join(parts)
    priced, missing, unclear = pricing_status(s, rfp.id)
    total = len(priced) + len(missing) + len(unclear)
    if total and (priced or unclear or rfp.waiting_on == "pricing"):
        text = f"{len(priced)}/{total} lanes priced"
        if unclear:
            text += f", {len(unclear)} unclear"
        out["pricing"] = text
    prop = proposal_for(s, rfp.id)
    if prop:
        out["quote"] = f"{prop.proposal_ref} · {prop.status.replace('_', ' ')}"
        dw = days_waiting(prop)
        if prop.status == "sent":
            out["shipper_reply"] = f"Waiting {dw} day(s)" if dw is not None else "Waiting for the shipper"
        elif prop.status in ("accepted", "rejected"):
            out["shipper_reply"] = prop.status.capitalize() + (f": {prop.reason}" if prop.reason else "")
        km = s.exec(select(KickoffMeeting).where(KickoffMeeting.proposal_id == prop.id)).first()
        if km:
            when = aware(km.scheduled_for)
            out["kickoff"] = f"{when:%b %d, %H:%M} UTC" if when else "Planned"
    return out


def rfp_progress(s: Session, rfp: Rfp) -> RfpProgressResponse:
    rows = s.exec(
        select(AgentStepRow).where(AgentStepRow.thread_ref == rfp.rfp_ref).order_by(col(AgentStepRow.id))
    ).all()
    steps = [
        StepInfo(
            id=r.id,
            node=r.node,
            action=r.action,
            status=r.status,
            created_at=aware(r.created_at),
            reasoning=r.reasoning,
            output=r.output,
        )
        for r in rows
    ]
    pending = [
        PendingCheckpoint(id=cp.id, type=cp.type, human_action=HUMAN_ACTION.get(cp.type, cp.type))
        for cp in pending_checkpoints(s, rfp.id)
    ]
    return build_progress(
        ProgressInput(
            rfp_ref=rfp.rfp_ref,
            rfp_status=rfp.status,
            waiting_on=rfp.waiting_on,
            graph=runtime.runner().status(rfp.rfp_ref),
            steps=steps,
            pending=pending,
            edges=_graph_edges(),
            summaries=_summaries(s, rfp),
        )
    )
