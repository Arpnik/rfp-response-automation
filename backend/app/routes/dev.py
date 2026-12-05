"""Dev-only: inject a simulated inbound email without a mailbox (simulator fallback, design §8.8)."""

import base64
import uuid

from fastapi import APIRouter, HTTPException

from ai_workflows.integrations.email.inbox import process_inbound
from backend.app.services import runtime
from models.api.request.inject_email import InjectEmailRequest
from models.config.settings import get_settings
from models.domain.email import AttachmentData, InboundEmail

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
            AttachmentData(file_name=a.file_name, content_type=a.content_type, content=base64.b64decode(a.content_b64))
            for a in req.attachments
        ],
    )
    runtime.submit(process_inbound, email, runtime.runner())
    return {"message_id": mid, "queued": True}
