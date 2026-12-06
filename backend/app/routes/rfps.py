"""RFP endpoints (design §14), plus actions, kickoff reschedule, and .ics download."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlmodel import Session, col, func, select

from ai_workflows.graphs.decisions import CheckpointError
from ai_workflows.nodes.kickoff_and_persist import send_kickoff_invite
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.repo import lanes_for, one, proposal_for, rfp_by_ref
from ai_workflows.tools.references.codes import new_rfp_ref
from backend.app.persistence.session import get_session
from backend.app.services import runtime
from backend.app.services.checkpoints import InvalidDecisionError, decide_checkpoint
from backend.app.services.progress import rfp_progress
from backend.app.services.rfp_emails import rfp_emails
from backend.app.services.views import (
    checkpoint_view,
    lane_detail,
    lane_summary,
    pricing_summary,
    proposal_view,
    rfp_view,
)
from models.api.request.checkpoint_decision import CheckpointDecisionRequest
from models.api.request.ingest_rfp import IngestRfpRequest
from models.api.request.kickoff_reschedule import KickoffRescheduleRequest
from models.api.request.rfp_action import RfpActionRequest
from models.api.request.shipper_decision import ShipperDecisionRequest
from models.api.response.agent_steps import AgentStepListResponse
from models.api.response.checkpoint import CheckpointResponse
from models.api.response.inbox_item import AttachmentView
from models.api.response.lane_detail import LaneDetailResponse
from models.api.response.proposal import ProposalResponse
from models.api.response.rfp import RfpResponse
from models.api.response.rfp_detail import RfpDetailResponse
from models.api.response.rfp_emails import RfpEmailsResponse
from models.api.response.rfp_list import RfpListResponse
from models.api.response.rfp_progress import RfpProgressResponse
from models.api.response.shipper_decision import ShipperDecisionResponse
from models.db.tables import AgentStepRow, Checkpoint, EmailAttachment, ImportJob, KickoffMeeting, Lane, Rfp
from models.domain.enums import Actor, CheckpointStatus, CheckpointType, ImportDataset, ImportStatus, RfpStatus
from models.events.agent_step import AgentStep

router = APIRouter(prefix="/rfps", tags=["rfps"])


def _rfp(s: Session, rfp_ref: str) -> Rfp:
    rfp = rfp_by_ref(s, rfp_ref)
    if rfp is None:
        raise HTTPException(404, f"RFP {rfp_ref} not found")
    return rfp


@router.post("", response_model=RfpResponse)
def start_rfp(req: IngestRfpRequest, s: Session = Depends(get_session)) -> RfpResponse:
    job = s.get(ImportJob, req.import_job_id)
    if job is None or job.dataset != ImportDataset.RFP_LANES:
        raise HTTPException(422, "Pick an RFP lane import.")
    if job.status == ImportStatus.REJECTED:
        raise HTTPException(422, "That import was rejected.")
    if s.exec(select(Rfp).where(Rfp.import_job_id == job.id)).first():
        raise HTTPException(409, "An RFP already uses this import.")
    ref = new_rfp_ref(lambda r: s.exec(select(Rfp).where(Rfp.rfp_ref == r)).first() is not None)
    rfp = Rfp(
        rfp_ref=ref,
        sender_address=req.sender_address.lower(),
        sender_name=req.sender_name,
        subject=req.subject,
        raw_text=req.notes,
        import_job_id=job.id,
        status=RfpStatus.RECEIVED,
    )
    s.add(rfp)
    s.commit()
    s.refresh(rfp)
    record_step(
        "ingest",
        "create_rfp",
        actor=Actor.HUMAN,
        source_ref=f"file:{job.file_name}",
        thread_ref=ref,
        import_job_id=job.id,
        reasoning=f"RFP {ref} created from an uploaded file for {req.sender_address}.",
    )
    runtime.submit(runtime.runner().start, ref, rfp.id)
    return rfp_view(s, rfp)


@router.get("", response_model=RfpListResponse)
def list_rfps(status: str | None = None, s: Session = Depends(get_session)) -> RfpListResponse:
    q = select(Rfp)
    if status:
        q = q.where(Rfp.status == status)
    items = [rfp_view(s, r) for r in s.exec(q.order_by(col(Rfp.id).desc())).all()]
    counts = dict(s.exec(select(Rfp.status, func.count()).group_by(Rfp.status)).all())
    return RfpListResponse(items=items, counts=counts)


@router.get("/{rfp_ref}", response_model=RfpDetailResponse)
def get_rfp(rfp_ref: str, s: Session = Depends(get_session)) -> RfpDetailResponse:
    rfp = _rfp(s, rfp_ref)
    cps = s.exec(select(Checkpoint).where(Checkpoint.rfp_id == rfp.id).order_by(col(Checkpoint.id).desc())).all()
    prop = proposal_for(s, rfp.id)
    return RfpDetailResponse(
        rfp=rfp_view(s, rfp),
        raw_text=rfp.raw_text,
        lanes=[lane_summary(s, ln) for ln in lanes_for(s, rfp.id)],
        checkpoints=[checkpoint_view(c, rfp.rfp_ref) for c in cps],
        proposal=proposal_view(s, prop) if prop else None,
        pricing=pricing_summary(s, rfp.id),
        import_job_id=rfp.import_job_id,
        attachments=[
            AttachmentView(id=a.id, file_name=a.file_name, content_type=a.content_type, import_job_id=a.import_job_id)
            for a in s.exec(
                select(EmailAttachment)
                .where(EmailAttachment.email_message_id == rfp.email_message_id)
                .order_by(col(EmailAttachment.id))
            ).all()
        ]
        if rfp.email_message_id
        else [],
        graph=runtime.runner().status(rfp.rfp_ref),
    )


@router.get("/{rfp_ref}/progress", response_model=RfpProgressResponse)
def get_progress(rfp_ref: str, s: Session = Depends(get_session)) -> RfpProgressResponse:
    """Stage pipeline and flowchart for one RFP: each stage's status, blockers, errors, and the path taken."""
    return rfp_progress(s, _rfp(s, rfp_ref))


@router.get("/{rfp_ref}/lanes/{lane_ref}", response_model=LaneDetailResponse)
def get_lane(rfp_ref: str, lane_ref: str, s: Session = Depends(get_session)) -> LaneDetailResponse:
    rfp = _rfp(s, rfp_ref)
    lane = s.exec(select(Lane).where(Lane.rfp_id == rfp.id, Lane.lane_ref == lane_ref)).first()
    if lane is None:
        raise HTTPException(404, f"Lane {lane_ref} not found")
    return lane_detail(s, lane)


@router.get("/{rfp_ref}/emails", response_model=RfpEmailsResponse)
def get_rfp_emails(rfp_ref: str, lane_ref: str | None = None, s: Session = Depends(get_session)) -> RfpEmailsResponse:
    """The RFP's emails, oldest first. With lane_ref: that lane's emails plus those about the whole RFP."""
    return rfp_emails(s, _rfp(s, rfp_ref), lane_ref)


@router.post("/{rfp_ref}/checkpoints/{checkpoint_id}/decision", response_model=CheckpointResponse)
def checkpoint_decision(
    rfp_ref: str, checkpoint_id: int, req: CheckpointDecisionRequest, s: Session = Depends(get_session)
) -> CheckpointResponse:
    try:
        decide_checkpoint(rfp_ref, checkpoint_id, req.status, req.decision, req.reviewer, req.notes)
    except InvalidDecisionError as e:
        raise HTTPException(422, str(e)) from e
    except CheckpointError as e:
        raise HTTPException(409, str(e)) from e
    s.expire_all()
    return checkpoint_view(one(s, Checkpoint, checkpoint_id), rfp_ref)


@router.get("/{rfp_ref}/proposal", response_model=ProposalResponse)
def get_proposal(rfp_ref: str, s: Session = Depends(get_session)) -> ProposalResponse:
    p = proposal_for(s, _rfp(s, rfp_ref).id)
    if p is None:
        raise HTTPException(404, "No proposal yet")
    return proposal_view(s, p)


@router.post("/{rfp_ref}/shipper/decision", response_model=ShipperDecisionResponse)
def shipper_decision(
    rfp_ref: str, req: ShipperDecisionRequest, s: Session = Depends(get_session)
) -> ShipperDecisionResponse:
    rfp = _rfp(s, rfp_ref)
    cp = s.exec(
        select(Checkpoint).where(
            Checkpoint.rfp_id == rfp.id,
            Checkpoint.type == CheckpointType.SHIPPER_REVIEW,
            Checkpoint.status == CheckpointStatus.PENDING,
        )
    ).first()
    if cp is None:
        raise HTTPException(409, "No new-shipper review is pending for this RFP.")
    if req.action == "link" and not req.shipper_id:
        raise HTTPException(422, "Pick the shipper to link to.")
    status = CheckpointStatus.REJECTED if req.action == "block" else CheckpointStatus.APPROVED
    decide_checkpoint(rfp_ref, cp.id, status, req.model_dump(exclude={"reviewer", "notes"}), req.reviewer, req.notes)
    return ShipperDecisionResponse(rfp_ref=rfp_ref, shipper_id=req.shipper_id, action=req.action, rfp_status=rfp.status)


@router.get("/{rfp_ref}/steps", response_model=AgentStepListResponse)
def rfp_steps(rfp_ref: str, lane_ref: str | None = None, s: Session = Depends(get_session)) -> AgentStepListResponse:
    q = select(AgentStepRow).where(AgentStepRow.thread_ref == rfp_ref)
    if lane_ref:
        q = q.where(AgentStepRow.lane_ref == lane_ref)
    rows = s.exec(q.order_by(col(AgentStepRow.id))).all()
    return AgentStepListResponse(items=[AgentStep.model_validate(r, from_attributes=True) for r in rows])


@router.post("/{rfp_ref}/actions")
def rfp_action(rfp_ref: str, req: RfpActionRequest, s: Session = Depends(get_session)) -> dict:
    _rfp(s, rfp_ref)
    r = runtime.runner()
    if req.action == "retry":
        runtime.submit(r.retry, rfp_ref)
        return {"accepted": True}
    if not any(w.get("waiting") == "pricing_reply" for w in r.waiting_for(rfp_ref)):
        raise HTTPException(409, "This RFP isn't waiting for pricing.")
    record_step(
        "api",
        req.action,
        actor=Actor.HUMAN,
        source_ref=f"human:{req.reviewer}",
        thread_ref=rfp_ref,
        reasoning=f"{req.reviewer} asked to {req.action.replace('_', ' ')}.",
    )
    runtime.submit(r.resume_if_waiting, rfp_ref, "pricing_reply", {"action": req.action})
    return {"accepted": True}


@router.put("/{rfp_ref}/kickoff", response_model=ProposalResponse)
def reschedule_kickoff(
    rfp_ref: str, req: KickoffRescheduleRequest, s: Session = Depends(get_session)
) -> ProposalResponse:
    rfp = _rfp(s, rfp_ref)
    p = proposal_for(s, rfp.id)
    if p is None or s.exec(select(KickoffMeeting).where(KickoffMeeting.proposal_id == p.id)).first() is None:
        raise HTTPException(409, "No kickoff meeting yet.")
    if s.exec(
        select(Checkpoint).where(
            Checkpoint.rfp_id == rfp.id,
            Checkpoint.type == CheckpointType.KICKOFF_APPROVAL,
            Checkpoint.status == CheckpointStatus.PENDING,
        )
    ).first():
        raise HTTPException(409, "Use the pending kickoff approval to set the first time.")
    send_kickoff_invite(rfp.id, p.id, req.reviewer, req.scheduled_for)
    record_step(
        "api",
        "reschedule_kickoff",
        actor=Actor.HUMAN,
        source_ref=f"human:{req.reviewer}",
        thread_ref=rfp_ref,
        reasoning=f"{req.reviewer} moved the kickoff to {req.scheduled_for.isoformat()} "
        f"and an updated invite was sent.",
    )
    s.expire_all()
    return proposal_view(s, p)


@router.get("/{rfp_ref}/kickoff.ics")
def kickoff_ics(rfp_ref: str, s: Session = Depends(get_session)):
    p = proposal_for(s, _rfp(s, rfp_ref).id)
    m = s.exec(select(KickoffMeeting).where(KickoffMeeting.proposal_id == p.id)).first() if p else None
    if p is None or m is None:
        raise HTTPException(404, "No kickoff meeting")
    return FileResponse(m.ics_ref, filename=f"{p.proposal_ref}_kickoff.ics", media_type="text/calendar")
