"""Audit trail for the Agent Orchestration panel, and WebSocket channels (design §4.4, §13)."""

from fastapi import APIRouter, Depends, WebSocket
from sqlmodel import Session, col, select

from backend.app.persistence.session import get_session
from backend.app.realtime.hub import hub
from models.api.response.agent_steps import AgentStepListResponse
from models.db.tables import AgentStepRow
from models.events.agent_step import AgentStep

router = APIRouter(tags=["steps"])


@router.get("/steps", response_model=AgentStepListResponse)
def all_steps(
    thread_ref: str | None = None,
    lane_ref: str | None = None,
    node: str | None = None,
    status: str | None = None,
    limit: int = 300,
    s: Session = Depends(get_session),
) -> AgentStepListResponse:
    q = select(AgentStepRow)
    if thread_ref:
        q = q.where(AgentStepRow.thread_ref == thread_ref)
    if lane_ref:
        q = q.where(AgentStepRow.lane_ref == lane_ref)
    if node:
        q = q.where(AgentStepRow.node == node)
    if status:
        q = q.where(AgentStepRow.status == status)
    rows = list(reversed(s.exec(q.order_by(col(AgentStepRow.id).desc()).limit(limit)).all()))
    return AgentStepListResponse(items=[AgentStep.model_validate(r, from_attributes=True) for r in rows])


@router.websocket("/rfps/{rfp_ref}/ws")
async def rfp_ws(ws: WebSocket, rfp_ref: str):
    await hub.serve(ws, f"rfp:{rfp_ref}")


@router.websocket("/inbox/ws")
async def inbox_ws(ws: WebSocket):
    await hub.serve(ws, "inbox")


@router.websocket("/steps/ws")
async def all_ws(ws: WebSocket):
    await hub.serve(ws, "all")
