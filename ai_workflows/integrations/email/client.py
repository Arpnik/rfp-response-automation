"""SMTP sending (design §8.3). Works with any Gmail account and app password."""

import smtplib
import time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Protocol

from ai_workflows.integrations.email import gmail_config as cfg
from models.domain.email import OutboundEmail


class EmailSendError(RuntimeError):
    pass


class EmailSender(Protocol):
    address: str

    def send(self, email: OutboundEmail) -> tuple[str, EmailMessage]: ...


def build_message(sender: str, email: OutboundEmail, display_name: str | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((display_name, sender)) if display_name else sender
    msg["To"] = email.to
    msg["Subject"] = email.subject
    msg["Date"] = formatdate(localtime=False, usegmt=True)
    domain = sender.split("@")[-1] if "@" in sender else "rfp.local"
    msg["Message-ID"] = make_msgid(domain=domain)
    if email.in_reply_to:
        msg["In-Reply-To"] = email.in_reply_to
    refs = [*email.references]
    if email.in_reply_to and email.in_reply_to not in refs:
        refs.append(email.in_reply_to)
    if refs:
        msg["References"] = " ".join(refs)
    for k, v in email.reference_headers.items():
        msg[k] = v
    msg.set_content(email.body)
    for a in email.attachments:
        maintype, _, subtype = a.content_type.partition("/")
        msg.add_attachment(a.content, maintype=maintype or "application", subtype=subtype or "octet-stream",
                           filename=a.file_name)
    return msg


class GmailSender:
    def __init__(self, address: str, app_password: str, display_name: str | None = None):
        if not address or not app_password:
            raise EmailSendError("Email address and app password are required; fill them in .env.")
        self.address = address
        self._password = app_password.replace(" ", "")
        self.display_name = display_name

    def send(self, email: OutboundEmail) -> tuple[str, EmailMessage]:
        """Send and return (Message-ID, message). Retries with backoff (design §15)."""
        msg = build_message(self.address, email, self.display_name)
        last: Exception | None = None
        for attempt in range(cfg.SEND_RETRIES):
            try:
                with smtplib.SMTP(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=30) as s:
                    s.starttls()
                    s.login(self.address, self._password)
                    s.send_message(msg)
                return msg["Message-ID"], msg
            except smtplib.SMTPAuthenticationError as e:
                raise EmailSendError(f"Gmail rejected the login for {self.address}: {e.smtp_error!r}") from e
            except (smtplib.SMTPException, OSError) as e:
                last = e
                time.sleep(cfg.SEND_BACKOFF_SECONDS * (2 ** attempt))
        raise EmailSendError(f"Sending failed after {cfg.SEND_RETRIES} attempts: {last}")
