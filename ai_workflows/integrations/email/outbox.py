"""Send from the app account and store the outbound message (design §8.3, §8.5).

Every outbound email carries its reference three ways: in the subject, in the X-RFP-Ref header,
and in a footer line. Its Message-ID is stored against the reference for threading matches.
"""

from collections.abc import Callable

from ai_workflows.integrations.email import config as cfg
from ai_workflows.integrations.email.client import EmailSender, EmailSendError, SmtpSender
from ai_workflows.integrations.email.templates import email_document, html_to_text
from ai_workflows.observability.langfuse_client import emit_span
from ai_workflows.observability.steps import record_step
from ai_workflows.persistence.db import session_scope
from ai_workflows.persistence.repo import now
from ai_workflows.tools.references.codes import footer, subject_with_ref
from models.config.settings import get_settings
from models.db.tables import EmailAttachment, EmailMessage
from models.domain.email import OutboundEmail
from models.domain.enums import EmailDirection


def _default_sender() -> EmailSender:
    s = get_settings()
    return SmtpSender(s.app_email, s.app_email_password, "RFP Response Team")


_sender_factory: Callable[[], EmailSender] = _default_sender


def set_sender_factory(factory: Callable[[], EmailSender] | None) -> None:
    global _sender_factory
    _sender_factory = factory or _default_sender


def send_app_email(
    email: OutboundEmail, *, reference: str, thread_ref: str, node: str, reasoning: str, lane_ref: str | None = None
) -> EmailMessage:
    if f"[{reference}]" not in email.subject:
        email.subject = subject_with_ref(reference, email.subject)
    if email.html is not None:
        if not email.body:
            email.body = html_to_text(email.html)
        if "<html" not in email.html:
            email.html = email_document(email.html, reference)  # styles + the reference footer
    if f"Reference: {reference}" not in email.body:
        email.body = email.body.rstrip() + footer(reference)
    limit_mb = get_settings().max_email_attachments_mb
    total = sum(len(a.content) for a in email.attachments)
    if total > limit_mb * 1024 * 1024:
        raise EmailSendError(
            f"The attachments add up to {total / 1024 / 1024:.1f} MB; the limit is {limit_mb:g} MB "
            "(MAX_EMAIL_ATTACHMENTS_MB). Nothing was sent."
        )
    email.reference_headers = {**email.reference_headers, cfg.REFERENCE_HEADER: reference}

    sender = _sender_factory()
    message_id, msg = sender.send(email)
    with session_scope() as s:
        row = EmailMessage(
            message_id=message_id,
            in_reply_to=email.in_reply_to,
            references=" ".join(email.references) or None,
            from_address=sender.address,
            to_address=email.to,
            subject=email.subject,
            body_text=email.body,
            body_html=email.html,
            raw_headers={k: str(v) for k, v in msg.items()},
            sent_at=now(),
            direction=EmailDirection.OUTBOUND,
            thread_ref=thread_ref,
            reference=reference,
            processed=True,
        )
        s.add(row)
        s.flush()
        for a in email.attachments:
            from ai_workflows.tools.imports.service import store_file

            path, h = store_file(a.content, a.file_name, "outbound")
            s.add(
                EmailAttachment(
                    email_message_id=row.id,
                    file_name=a.file_name,
                    content_type=a.content_type,
                    file_hash=h,
                    stored_path=path,
                )
            )
    emit_span(
        "email.send",
        input={"to": email.to, "subject": email.subject},
        metadata={"message_id": message_id, "reference": reference},
    )
    record_step(
        node,
        "send_email",
        source_ref=f"email:{message_id}",
        thread_ref=thread_ref,
        lane_ref=lane_ref,
        email_message_id=row.id,
        reasoning=reasoning,
        output={
            "to": email.to,
            "subject": email.subject,
            "message_id": message_id,
            "attachments": [a.file_name for a in email.attachments],
        },
    )
    return row
