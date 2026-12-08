"""Dev-only: inject a simulated inbound email without a mailbox (simulator fallback, design §8.8)."""

import base64
import uuid

from fastapi import APIRouter, HTTPException
from sqlmodel import select

from ai_workflows.integrations.email.client import EmailSendError, SmtpSender
from ai_workflows.integrations.email.inbox import process_inbound
from ai_workflows.nodes._pricing import mock_pricing_reply
from ai_workflows.persistence.db import session_scope
from ai_workflows.tools.imports.filenames import safe_file_name
from backend.app.services import runtime
from models.api.request.inject_email import InjectEmailRequest
from models.config.settings import get_settings
from models.db.tables import Rfp
from models.domain.email import AttachmentData, InboundEmail, OutboundEmail

router = APIRouter(prefix="/dev", tags=["dev"])


@router.post("/inject-email")
def inject_email(req: InjectEmailRequest) -> dict:
    s = get_settings()
    if not s.dev_email_injection:
        raise HTTPException(403, "Email injection is off (DEV_EMAIL_INJECTION=false).")
    mid = f"<sim-{uuid.uuid4().hex}@simulator.local>"
    email = InboundEmail(
        message_id=mid,
        from_address=req.from_address.lower(),
        from_name=req.from_name,
        to_address=s.app_email or "app@simulator.local",
        subject=req.subject,
        body_text=req.body_text,
        in_reply_to=req.in_reply_to,
        references=req.in_reply_to,
        raw_headers={"X-Simulator": "inject"},
        spf=req.spf,
        dkim=req.dkim,
        dmarc=req.dmarc,
        spam_verdict=req.spam_verdict,
        folder="INBOX",
        attachments=[
            AttachmentData(
                file_name=safe_file_name(a.file_name, "attachment"),
                content_type=a.content_type,
                content=base64.b64decode(a.content_b64),
            )
            for a in req.attachments
        ],
    )
    runtime.submit(process_inbound, email, runtime.runner())
    return {"message_id": mid, "queued": True}


@router.post("/rfps/{rfp_ref}/simulate-pricing-reply")
def simulate_pricing_reply(rfp_ref: str) -> dict:
    """Play the pricing team: reply pricing every lane still missing or unclear. Like the simulator, it is
    sent from the real pricing mailbox when PRICING_EMAIL_PASSWORD is set (read on the next poll), and
    injected otherwise."""
    st = get_settings()
    if not st.dev_email_injection:
        raise HTTPException(403, "Simulation is off (DEV_EMAIL_INJECTION=false).")
    if not st.pricing_email:
        raise HTTPException(422, "Set PRICING_EMAIL first: pricing replies are only trusted from that address.")
    with session_scope() as s:
        rfp = s.exec(select(Rfp).where(Rfp.rfp_ref == rfp_ref)).first()
        if rfp is None:
            raise HTTPException(404, "RFP not found")
        subject, body, n = mock_pricing_reply(s, rfp.id, rfp_ref)
    if n == 0:
        raise HTTPException(409, "Every lane already has a clear price; nothing to simulate.")
    if st.pricing_email_password:
        try:
            SmtpSender(st.pricing_email, st.pricing_email_password, "Pricing Desk").send(
                OutboundEmail(to=st.app_email, subject=subject, body=body)
            )
        except EmailSendError as e:
            raise HTTPException(502, f"Sending from the pricing mailbox failed: {e}") from e
        return {"via": "email", "lanes": n, "message": f"Sent from {st.pricing_email}; read on the next poll."}
    inject_email(
        InjectEmailRequest(from_address=st.pricing_email, from_name="Pricing Desk", subject=subject, body_text=body)
    )
    return {"via": "inject", "lanes": n, "message": "Injected; it is being read now."}
