"""Every mail-provider setting in one place (design §8.9).

The app talks plain SMTP and IMAP, so switching provider is a .env change: set EMAIL_PROVIDER to one of
the presets below (and the new account's address and app password). A provider without a preset works
with EMAIL_PROVIDER=custom and the EMAIL_SMTP_* / EMAIL_IMAP_* overrides, which also win over a preset.
"""

from dataclasses import dataclass, replace
from typing import Literal

from models.config.settings import EnvSettings, get_settings

# Provider-neutral constants.
INBOX_FOLDER = "INBOX"
FETCH_WINDOW_DAYS = 7  # how far back each poll looks; duplicates are dropped by Message-ID
SEND_RETRIES = 3
SEND_BACKOFF_SECONDS = 2.0
REFERENCE_HEADER = "X-RFP-Ref"
SMTP_TIMEOUT_SECONDS = 30
# Tried in order when the server doesn't flag its spam folder with \Junk (RFC 6154).
SPAM_FOLDER_NAMES = ("Bulk", "Bulk Mail", "Spam", "Junk", "[Gmail]/Spam")

Security = Literal["ssl", "starttls"]


class EmailConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class MailServer:
    name: str
    smtp_host: str
    smtp_port: int
    smtp_security: Security  # ssl: implicit TLS (usually 465); starttls: upgrade after connect (usually 587)
    imap_host: str
    imap_port: int  # always implicit TLS
    spam_folder: str | None = None  # None: find the folder the server flags as \Junk


PRESETS: dict[str, MailServer] = {
    "yahoo": MailServer("Yahoo Mail", "smtp.mail.yahoo.com", 465, "ssl", "imap.mail.yahoo.com", 993),
    "gmail": MailServer("Gmail", "smtp.gmail.com", 587, "starttls", "imap.gmail.com", 993, "[Gmail]/Spam"),
    "aol": MailServer("AOL Mail", "smtp.aol.com", 465, "ssl", "imap.aol.com", 993),
    "icloud": MailServer("iCloud Mail", "smtp.mail.me.com", 587, "starttls", "imap.mail.me.com", 993),
    "zoho": MailServer("Zoho Mail", "smtp.zoho.com", 465, "ssl", "imap.zoho.com", 993),
    "fastmail": MailServer("Fastmail", "smtp.fastmail.com", 465, "ssl", "imap.fastmail.com", 993),
}


def mail_server(settings: EnvSettings | None = None) -> MailServer:
    """The server settings in force: the EMAIL_PROVIDER preset, with any EMAIL_SMTP_* / EMAIL_IMAP_* overrides."""
    s = settings or get_settings()
    key = s.email_provider.strip().lower()
    base = PRESETS.get(key)
    if base is None:
        if not (s.email_smtp_host and s.email_imap_host):
            known = ", ".join(PRESETS)
            raise EmailConfigError(
                f"EMAIL_PROVIDER={s.email_provider!r} has no preset ({known}); "
                "set EMAIL_SMTP_HOST and EMAIL_IMAP_HOST (and ports) for a custom provider."
            )
        base = MailServer(s.email_provider or "custom", "", 587, "starttls", "", 993)
    security = s.email_smtp_security.strip().lower()
    if security and security not in ("ssl", "starttls"):
        raise EmailConfigError(f"EMAIL_SMTP_SECURITY must be 'ssl' or 'starttls', not {s.email_smtp_security!r}.")
    return replace(
        base,
        smtp_host=s.email_smtp_host or base.smtp_host,
        smtp_port=s.email_smtp_port or base.smtp_port,
        smtp_security=security or base.smtp_security,  # type: ignore[arg-type]
        imap_host=s.email_imap_host or base.imap_host,
        imap_port=s.email_imap_port or base.imap_port,
        spam_folder=s.email_spam_folder or base.spam_folder,
    )
