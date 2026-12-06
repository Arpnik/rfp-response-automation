"""GET /inbox, GET /inbox/{id}, POST /inbox/{id}/triage, GET /attachments/{id}[/preview] (design §8.12, §14)."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlmodel import Session, col, func, select

from ai_workflows.integrations.email.inbox import ReprocessRefused, manual_triage, reprocess_email
from ai_workflows.persistence.repo import aware, one
from ai_workflows.tools.imports.reader import list_sheets, read_sheet
from backend.app.persistence.session import get_session
from backend.app.services import runtime
from backend.app.services.rfp_emails import reprocess_view
from models.api.request.manual_triage import ManualTriageRequest
from models.api.request.reprocess_email import ReprocessEmailRequest
from models.api.response.attachment_preview import AttachmentPreviewResponse
from models.api.response.inbox_item import AttachmentView, InboxItemResponse, ReferenceOption, TriageView
from models.api.response.inbox_list import InboxListResponse, InboxSummary
from models.api.response.manual_triage import ManualTriageResponse
from models.api.response.reprocess_email import ReprocessEmailResponse
from models.config.settings import get_settings
from models.db.tables import EmailAttachment, EmailMessage, EmailTriageRow, Lane, Proposal, Reference, ReviewItem, Rfp
from models.domain.enums import EmailDirection, ReviewStatus

router = APIRouter(tags=["inbox"])


def _current_triage(s: Session, email_id: int) -> EmailTriageRow | None:
    return s.exec(
        select(EmailTriageRow).where(EmailTriageRow.email_message_id == email_id, EmailTriageRow.is_current == True)
    ).first()


@router.get("/inbox", response_model=InboxListResponse)
def list_inbox(
    label: str | None = None,
    direction: str = EmailDirection.INBOUND,
    limit: int = 200,
    s: Session = Depends(get_session),
) -> InboxListResponse:
    q = select(EmailMessage).where(EmailMessage.direction == direction)
    if label:
        q = q.where(EmailMessage.current_label == label)
    rows = s.exec(q.order_by(col(EmailMessage.id).desc()).limit(limit)).all()
    counts = dict(
        s.exec(
            select(EmailMessage.current_label, func.count())
            .where(EmailMessage.direction == EmailDirection.INBOUND)
            .group_by(EmailMessage.current_label)
        ).all()
    )
    items = []
    for r in rows:
        t = _current_triage(s, r.id)
        has_att = s.exec(select(EmailAttachment.id).where(EmailAttachment.email_message_id == r.id)).first() is not None
        items.append(
            InboxSummary(
                id=r.id,
                message_id=r.message_id,
                from_address=r.from_address,
                from_name=r.from_name,
                subject=r.subject,
                received_at=aware(r.received_at or r.sent_at),
                label=r.current_label,
                method=t.method if t else None,
                confidence=t.confidence if t else None,
                review_reason=t.review_reason if t else None,
                thread_ref=r.thread_ref,
                has_attachments=has_att,
                processed=r.processed,
            )
        )
    return InboxListResponse(
        items=items, counts={str(k): v for k, v in counts.items()}, threshold=get_settings().triage_min_confidence
    )


def _reference_options(s: Session) -> list[ReferenceOption]:
    out = []
    for ref in s.exec(select(Reference).order_by(col(Reference.id).desc()).limit(500)).all():
        rfp = s.get(Rfp, ref.rfp_id) if ref.rfp_id else None
        if ref.kind == "lane" and ref.lane_id:
            ln = one(s, Lane, ref.lane_id)
            desc = f"Lane {ln.origin} → {ln.destination}"
        elif ref.kind == "proposal" and ref.proposal_id:
            p = one(s, Proposal, ref.proposal_id)
            desc = f"Proposal ({p.status}) for {rfp.rfp_ref if rfp else '?'}"
        else:
            desc = f"RFP from {rfp.sender_address if rfp else '?'}"
        out.append(ReferenceOption(ref=ref.ref, kind=ref.kind, rfp_ref=rfp.rfp_ref if rfp else None, description=desc))
    return out


@router.get("/inbox/{email_id}", response_model=InboxItemResponse)
def get_email(email_id: int, s: Session = Depends(get_session)) -> InboxItemResponse:
    r = s.get(EmailMessage, email_id)
    if r is None:
        raise HTTPException(404, "Email not found")
    atts = s.exec(select(EmailAttachment).where(EmailAttachment.email_message_id == email_id)).all()
    triage = s.exec(
        select(EmailTriageRow)
        .where(EmailTriageRow.email_message_id == email_id)
        .order_by(col(EmailTriageRow.id).desc())
    ).all()
    reviews = s.exec(
        select(ReviewItem).where(ReviewItem.email_message_id == email_id, ReviewItem.status == ReviewStatus.OPEN)
    ).all()
    return InboxItemResponse(
        id=r.id,
        message_id=r.message_id,
        direction=r.direction,
        from_address=r.from_address,
        from_name=r.from_name,
        to_address=r.to_address,
        subject=r.subject,
        body_text=r.body_text,
        raw_headers=r.raw_headers,
        received_at=aware(r.received_at or r.sent_at),
        spf=r.spf,
        dkim=r.dkim,
        dmarc=r.dmarc,
        spam_verdict=r.spam_verdict,
        thread_ref=r.thread_ref,
        label=r.current_label,
        processed=r.processed,
        reprocess=reprocess_view(r),
        attachments=[
            AttachmentView(id=a.id, file_name=a.file_name, content_type=a.content_type, import_job_id=a.import_job_id)
            for a in atts
        ],
        triage=[
            TriageView(
                **t.model_dump(include=set(TriageView.model_fields) - {"created_at"}), created_at=aware(t.created_at)
            )
            for t in triage
        ],
        open_review_reasons=[x.reason for x in reviews],
        threshold=get_settings().triage_min_confidence,
        reference_options=_reference_options(s),
    )


@router.post("/inbox/{email_id}/triage", response_model=ManualTriageResponse)
def triage_manually(email_id: int, req: ManualTriageRequest, s: Session = Depends(get_session)) -> ManualTriageResponse:
    if s.get(EmailMessage, email_id) is None:
        raise HTTPException(404, "Email not found")
    if req.label == "needs_review":
        raise HTTPException(400, "Choose RFP, pricing reply, shipper reply, or other.")
    try:
        # Validate the reference now; the graph work runs in the background.
        if req.reference and not s.exec(select(Reference).where(Reference.ref == req.reference.upper())).first():
            raise ValueError(f"Unknown reference {req.reference}.")
        if req.label in ("pricing_reply", "shipper_reply") and not req.reference:
            raise ValueError("Pick the lane, RFP, or proposal this reply belongs to.")
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    runtime.submit(manual_triage, email_id, req.label, req.reviewer, req.reference, runtime.runner(), req.notes)
    return ManualTriageResponse(email_id=email_id, label=req.label, reference=req.reference, thread_ref=None)


@router.post("/inbox/{email_id}/reprocess", response_model=ReprocessEmailResponse)
def reprocess(email_id: int, req: ReprocessEmailRequest, s: Session = Depends(get_session)) -> ReprocessEmailResponse:
    """Read a pricing or shipper reply again (e.g. after a prompt fix). Refused (409) when it could do harm."""
    if s.get(EmailMessage, email_id) is None:
        raise HTTPException(404, "Email not found")
    runner = runtime.runner()
    try:
        rfp_ref, label, runs_now = reprocess_email(email_id, req.reviewer, runner)
    except ReprocessRefused as e:
        raise HTTPException(409, str(e)) from e
    if runs_now:
        runtime.submit(runner.resume_if_waiting, rfp_ref, label)
    return ReprocessEmailResponse(
        email_id=email_id,
        rfp_ref=rfp_ref,
        runs_now=runs_now,
        message="Reading it again now."
        if runs_now
        else f"Queued: {rfp_ref} will read it when it next waits for this kind of reply.",
    )


# Types a browser may show in a tab. Anything else (HTML, SVG, scripts, Office files) only downloads,
# because the content type comes from the email's sender.
INLINE_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "text/plain", "text/csv"}
PREVIEW_SUFFIXES = {".csv", ".xlsx", ".xlsm", ".xls"}
PREVIEW_ROWS = 50


def _attachment(s: Session, attachment_id: int) -> EmailAttachment:
    a = s.get(EmailAttachment, attachment_id)
    if a is None or not Path(a.stored_path).is_file():
        raise HTTPException(404, "Attachment not found")
    return a


@router.get("/attachments/{attachment_id}")
def download_attachment(attachment_id: int, inline: bool = False, s: Session = Depends(get_session)):
    """Download an email attachment, or with ?inline=1 show a PDF, image, or text file in the browser."""
    a = _attachment(s, attachment_id)
    ctype = (a.content_type or "").split(";")[0].strip().lower()
    show = inline and ctype in INLINE_TYPES
    return FileResponse(
        a.stored_path,
        filename=a.file_name,
        media_type=ctype if show else (a.content_type or "application/octet-stream"),
        content_disposition_type="inline" if show else "attachment",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/attachments/{attachment_id}/preview", response_model=AttachmentPreviewResponse)
def preview_attachment(
    attachment_id: int, sheet: str | None = None, s: Session = Depends(get_session)
) -> AttachmentPreviewResponse:
    """The first rows of a CSV or Excel attachment (one sheet at a time)."""
    a = _attachment(s, attachment_id)
    if Path(a.file_name).suffix.lower() not in PREVIEW_SUFFIXES:
        raise HTTPException(415, "Only CSV and Excel attachments can be previewed; download it instead.")
    content = Path(a.stored_path).read_bytes()
    try:
        sheets = list_sheets(content, a.file_name)
        if sheet is not None and sheet not in sheets:
            raise HTTPException(404, f"No sheet named '{sheet}'.")
        data = read_sheet(content, a.file_name, sheet or (sheets[0] if sheets else None))
    except HTTPException:
        raise
    except Exception as e:  # unreadable or corrupt file
        raise HTTPException(422, f"Could not read {a.file_name}: {e}") from e
    return AttachmentPreviewResponse(
        attachment_id=a.id,
        file_name=a.file_name,
        sheets=sheets,
        sheet=data.sheet_name,
        headers=data.headers,
        rows=data.rows[:PREVIEW_ROWS],
        total_rows=len(data.rows),
    )
