"""Every email of one RFP (received and sent), oldest first, with the lanes each one concerns.

An email concerns a lane when it names the lane reference (pricing requests, follow-ups, most pricing
replies) or when a price for the lane was read from it (a reply matched by airports). Emails that name
no lane, such as the original RFP or a shipper reply, concern the whole RFP.
"""

import re

from sqlmodel import Session, col, or_, select

from ai_workflows.integrations.email.inbox import reprocess_blocker
from ai_workflows.persistence.repo import aware, lanes_for
from backend.app.services import runtime
from models.api.response.inbox_item import AttachmentView
from models.api.response.reprocess_view import ReprocessView
from models.api.response.rfp_emails import EmailKind, RfpEmailsResponse, RfpEmailView
from models.config.settings import get_settings
from models.db.tables import EmailAttachment, EmailMessage, Lane, PricingRequest, PricingResponse, Rfp
from models.domain.enums import EmailDirection, EmailLabel


def _kind(e: EmailMessage, rfp: Rfp, pricing_address: str) -> EmailKind:
    if e.id == rfp.email_message_id:
        return "rfp"
    if e.direction == EmailDirection.OUTBOUND:
        return "pricing_request" if e.to_address.lower() == pricing_address else "to_shipper"
    if e.current_label == EmailLabel.PRICING_REPLY:
        return "pricing_reply"
    if e.current_label == EmailLabel.SHIPPER_REPLY:
        return "shipper_reply"
    return "other"


def reprocess_view(e: EmailMessage) -> ReprocessView | None:
    """For a received pricing or shipper reply: may it be read again now, and if not, why."""
    if e.direction != EmailDirection.INBOUND or e.current_label not in (
        EmailLabel.PRICING_REPLY,
        EmailLabel.SHIPPER_REPLY,
    ):
        return None
    reason = reprocess_blocker(e.id, runtime.runner())
    return ReprocessView(allowed=reason is None, reason=reason)


def rfp_emails(s: Session, rfp: Rfp, lane_ref: str | None = None) -> RfpEmailsResponse:
    lanes = lanes_for(s, rfp.id)
    lane_refs = [ln.lane_ref for ln in lanes]
    # Lanes priced from each email (a reply with no lane references is still tied to its lanes here).
    priced: dict[int, set[str]] = {}
    for email_id, ref in s.exec(
        select(PricingResponse.email_message_id, Lane.lane_ref)
        .join(PricingRequest, col(PricingResponse.pricing_request_id) == col(PricingRequest.id))
        .join(Lane, col(PricingRequest.lane_id) == col(Lane.id))
        .where(Lane.rfp_id == rfp.id, col(PricingResponse.email_message_id).is_not(None))
    ).all():
        priced.setdefault(email_id or 0, set()).add(ref)

    ids = [i for i in [rfp.email_message_id, *priced] if i]
    emails = s.exec(
        select(EmailMessage)
        .where(or_(EmailMessage.thread_ref == rfp.rfp_ref, col(EmailMessage.id).in_(ids)))
        .order_by(col(EmailMessage.id))
    ).all()
    atts: dict[int, list[AttachmentView]] = {}
    for a in s.exec(
        select(EmailAttachment)
        .where(col(EmailAttachment.email_message_id).in_([e.id for e in emails]))
        .order_by(col(EmailAttachment.id))
    ).all():
        atts.setdefault(a.email_message_id, []).append(
            AttachmentView(id=a.id, file_name=a.file_name, content_type=a.content_type, import_job_id=a.import_job_id)
        )

    pricing_address = (get_settings().pricing_email or "").lower()
    out = []
    for e in emails:
        text = f"{e.subject}\n{e.body_text}"
        named = {r for r in lane_refs if re.search(rf"\b{re.escape(r)}\b", text, re.I)}
        refs = sorted(named | priced.get(e.id, set()))
        if lane_ref and refs and lane_ref not in refs:
            continue  # about other lanes only
        out.append(
            RfpEmailView(
                id=e.id,
                direction=e.direction,
                kind=_kind(e, rfp, pricing_address),
                from_address=e.from_address,
                from_name=e.from_name,
                to_address=e.to_address,
                subject=e.subject,
                body_text=e.body_text,
                body_html=e.body_html,
                at=aware(e.received_at or e.sent_at),
                lane_refs=refs,
                attachments=atts.get(e.id, []),
                processed=e.processed,
                reprocess=reprocess_view(e),
            )
        )
    return RfpEmailsResponse(emails=out)
