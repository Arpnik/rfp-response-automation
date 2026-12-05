"""IMAP reading (design §8.3). Reads the whole folder from any sender; duplicates are dropped downstream."""

import hashlib
import imaplib
import re
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from typing import Protocol

from ai_workflows.integrations.email import gmail_config as cfg
from models.domain.email import AttachmentData, InboundEmail


class EmailReadError(RuntimeError):
    pass


class EmailReader(Protocol):
    address: str

    def fetch_new(self) -> list[InboundEmail]: ...


_AUTH_RE = {k: re.compile(rf"\b{k}=(\w+)", re.I) for k in ("spf", "dkim", "dmarc")}


def parse_auth_results(header_value: str | None) -> dict[str, str]:
    """Pull spf/dkim/dmarc verdicts from Gmail's Authentication-Results header. Missing -> 'missing'."""
    out = {}
    for k, rx in _AUTH_RE.items():
        m = rx.search(header_value or "")
        out[k] = m.group(1).lower() if m else "missing"
    return out


def _body_text(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    text = part.get_content()
    if part.get_content_type() == "text/html":
        text = re.sub(r"<br\s*/?>|</p>", "\n", text, flags=re.I)
        text = re.sub(r"<[^>]+>", "", text)
    return text.strip()


def parse_message(raw: bytes, folder: str = cfg.INBOX_FOLDER) -> InboundEmail:
    msg: EmailMessage = message_from_bytes(raw, policy=policy.default)  # type: ignore[assignment]
    from_name, from_addr = (getaddresses([str(msg.get("From", ""))]) or [("", "")])[0]
    to_addrs = ", ".join(a for _, a in getaddresses([str(msg.get("To", ""))]))
    try:
        received = parsedate_to_datetime(str(msg["Date"])) if msg["Date"] else None
    except (TypeError, ValueError):
        received = None
    attachments = []
    for part in msg.iter_attachments():
        payload = part.get_payload(decode=True) or b""
        attachments.append(AttachmentData(file_name=part.get_filename() or "attachment",
                                          content_type=part.get_content_type(), content=payload))
    auth = parse_auth_results(str(msg.get("Authentication-Results", "")) or None)
    spam = "spam" if folder == cfg.SPAM_FOLDER else (str(msg.get("X-Spam-Flag")) if msg.get("X-Spam-Flag") else None)
    message_id = str(msg.get("Message-ID", "")).strip() or f"<no-id-{hashlib.sha256(raw).hexdigest()[:24]}@local>"
    return InboundEmail(
        message_id=message_id,
        in_reply_to=str(msg["In-Reply-To"]).strip() if msg["In-Reply-To"] else None,
        references=str(msg["References"]).strip() if msg["References"] else None,
        from_address=from_addr.lower(),
        from_name=from_name or None,
        to_address=to_addrs,
        subject=str(msg.get("Subject", "")),
        body_text=_body_text(msg),
        raw_headers={k: str(v) for k, v in msg.items()},
        raw_source=raw,
        received_at=received.astimezone(UTC) if received and received.tzinfo else received,
        attachments=attachments,
        spf=auth["spf"], dkim=auth["dkim"], dmarc=auth["dmarc"],
        spam_verdict=spam,
        folder=folder,
    )


class GmailReader:
    def __init__(self, address: str, app_password: str, folders: tuple[str, ...] = (cfg.INBOX_FOLDER,)):
        if not address or not app_password:
            raise EmailReadError("Email address and app password are required; fill them in .env.")
        self.address = address
        self._password = app_password.replace(" ", "")
        self.folders = folders

    def fetch_new(self, since_days: int = cfg.FETCH_WINDOW_DAYS) -> list[InboundEmail]:
        since = (datetime.now(UTC) - timedelta(days=since_days)).strftime("%d-%b-%Y")
        out: list[InboundEmail] = []
        try:
            with imaplib.IMAP4_SSL(cfg.IMAP_HOST, cfg.IMAP_PORT) as imap:
                imap.login(self.address, self._password)
                for folder in self.folders:
                    status, _ = imap.select(f'"{folder}"', readonly=True)
                    if status != "OK":
                        continue
                    status, data = imap.uid("search", None, f"SINCE {since}")
                    if status != "OK" or not data or not data[0]:
                        continue
                    for uid in data[0].split():
                        status, msg_data = imap.uid("fetch", uid, "(BODY.PEEK[])")
                        if status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                            continue
                        out.append(parse_message(msg_data[0][1], folder))
        except imaplib.IMAP4.error as e:
            raise EmailReadError(f"Gmail IMAP error for {self.address}: {e}") from e
        return out
