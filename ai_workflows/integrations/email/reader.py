"""IMAP reading (design §8.3). Reads the whole folder from any sender; duplicates are dropped downstream."""

import hashlib
import imaplib
import re
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from typing import Protocol

from ai_workflows.integrations.email import config as cfg
from ai_workflows.integrations.email.config import MailServer, mail_server
from ai_workflows.integrations.email.templates import html_to_text
from ai_workflows.tools.imports.filenames import safe_file_name
from models.domain.email import AttachmentData, InboundEmail


class EmailReadError(RuntimeError):
    pass


class EmailReader(Protocol):
    address: str

    def fetch_new(self) -> list[InboundEmail]: ...


_AUTH_RE = {k: re.compile(rf"\b{k}=(\w+)", re.I) for k in ("spf", "dkim", "dmarc")}


def parse_auth_results(header_value: str | None) -> dict[str, str]:
    """Pull spf/dkim/dmarc verdicts from the Authentication-Results header the receiving server adds.

    Missing -> 'missing'.
    """
    out = {}
    for k, rx in _AUTH_RE.items():
        m = rx.search(header_value or "")
        out[k] = m.group(1).lower() if m else "missing"
    return out


_TABLE_RE = re.compile(r"<table\b", re.I)


def _body_text(msg: EmailMessage) -> str:
    """The body as text. The plain-text part is the author's own wording, so it is preferred, except
    when the HTML part holds a table: mail clients flatten a table's plain-text copy into one run of
    words wrapped at ~76 characters, so cells can't be told apart. Then the HTML is read instead, one
    ' | '-separated line per table row (the same form as attachment tables)."""
    plain, html_part = msg.get_body(preferencelist=("plain",)), msg.get_body(preferencelist=("html",))
    markup = str(html_part.get_content()) if html_part is not None else ""
    if markup and (plain is None or _TABLE_RE.search(markup)):
        return html_to_text(markup)
    return str(plain.get_content()).strip() if plain is not None else ""


def parse_message(raw: bytes, folder: str = cfg.INBOX_FOLDER, *, in_spam: bool = False) -> InboundEmail:
    msg: EmailMessage = message_from_bytes(raw, policy=policy.default)
    from_name, from_addr = (getaddresses([str(msg.get("From", ""))]) or [("", "")])[0]
    to_addrs = ", ".join(a for _, a in getaddresses([str(msg.get("To", ""))]))
    try:
        received = parsedate_to_datetime(str(msg["Date"])) if msg["Date"] else None
    except (TypeError, ValueError):
        received = None
    attachments = []
    for part in msg.iter_attachments():
        payload = part.get_payload(decode=True) or b""
        attachments.append(
            AttachmentData(
                file_name=safe_file_name(part.get_filename(), "attachment"),
                content_type=part.get_content_type(),
                content=payload,
            )
        )
    auth = parse_auth_results(str(msg.get("Authentication-Results", "")) or None)
    spam = "spam" if in_spam else (str(msg.get("X-Spam-Flag")) if msg.get("X-Spam-Flag") else None)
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
        spf=auth["spf"],
        dkim=auth["dkim"],
        dmarc=auth["dmarc"],
        spam_verdict=spam,
        folder=folder,
    )


_LIST_RE = re.compile(r'^\((?P<flags>[^)]*)\)\s+(?:"[^"\\]*(?:\\.[^"\\]*)*"|NIL)\s+(?P<name>\S.*)$')


def find_spam_folder(list_lines: list[bytes | str], preferred: str | None = None) -> str | None:
    """Pick the spam folder from an IMAP LIST response: the configured name, else the \\Junk-flagged
    folder (RFC 6154), else a common name. Yahoo calls it "Bulk", Gmail "[Gmail]/Spam"."""
    folders: dict[str, str] = {}
    for raw in list_lines:
        line = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
        m = _LIST_RE.match(line.strip())
        if m:
            folders[m.group("name").strip().strip('"')] = m.group("flags").lower()
    if preferred:
        return preferred if preferred in folders or not folders else None
    for name, flags in folders.items():
        if "\\junk" in flags:
            return name
    lower = {n.lower(): n for n in folders}
    return next((lower[c.lower()] for c in cfg.SPAM_FOLDER_NAMES if c.lower() in lower), None)


class ImapReader:
    """Reads INBOX (and optionally the spam folder) over IMAP with BODY.PEEK, so messages stay unread."""

    def __init__(
        self, address: str, app_password: str, *, include_spam: bool = False, server: MailServer | None = None
    ):
        if not address or not app_password:
            raise EmailReadError("Email address and app password are required; fill them in .env.")
        self.address = address
        self._password = app_password.replace(" ", "")
        self.include_spam = include_spam
        self.server = server or mail_server(address)

    def _identify(self, imap: imaplib.IMAP4_SSL) -> None:
        # Some providers (Yahoo, AOL) expect the RFC 2971 ID command before mailbox commands.
        try:
            _, caps = imap.capability()
            if caps and b"ID" in caps[0].split():
                imap.xatom("ID", '("name" "rfp-response-automation")')
        except imaplib.IMAP4.error:
            pass

    def fetch_new(self, since_days: int = cfg.FETCH_WINDOW_DAYS) -> list[InboundEmail]:
        since = (datetime.now(UTC) - timedelta(days=since_days)).strftime("%d-%b-%Y")
        out: list[InboundEmail] = []
        srv = self.server
        try:
            with imaplib.IMAP4_SSL(srv.imap_host, srv.imap_port) as imap:
                imap.login(self.address, self._password)
                self._identify(imap)
                folders = [(cfg.INBOX_FOLDER, False)]
                if self.include_spam:
                    _, listing = imap.list()
                    spam = find_spam_folder([x for x in listing or [] if isinstance(x, bytes)], srv.spam_folder)
                    if spam:
                        folders.append((spam, True))
                for folder, in_spam in folders:
                    status, _ = imap.select(f'"{folder}"', readonly=True)
                    if status != "OK":
                        continue
                    status, data = imap.uid("search", f"SINCE {since}")
                    if status != "OK" or not data or not data[0]:
                        continue
                    for uid in data[0].split():
                        status, msg_data = imap.uid("fetch", uid, "(BODY.PEEK[])")
                        if status != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                            continue
                        out.append(parse_message(msg_data[0][1], folder, in_spam=in_spam))
        except (imaplib.IMAP4.error, OSError) as e:
            raise EmailReadError(f"{srv.name} IMAP error for {self.address} at {srv.imap_host}: {e}") from e
        return out
