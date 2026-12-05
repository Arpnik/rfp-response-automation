"""Every mail-provider setting in one place (design §8.9).

The app talks plain SMTP and IMAP, and picks each account's servers from its email address: a Yahoo
address uses Yahoo's servers, a Gmail address Gmail's, and so on. Switching provider is therefore just a
new address and app password in .env. An address on a domain without a preset (for example a company
domain) needs the EMAIL_SMTP_* / EMAIL_IMAP_* settings, which also win over a preset when set.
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

# Exact domains, then the first label of the domain (covers regional domains such as yahoo.co.uk).
DOMAINS: dict[str, str] = {
    "icloud.com": "icloud",
    "me.com": "icloud",
    "mac.com": "icloud",
    "zoho.com": "zoho",
    "zohomail.com": "zoho",
    "fastmail.com": "fastmail",
    "fastmail.fm": "fastmail",
}
FIRST_LABELS: dict[str, str] = {
    "yahoo": "yahoo",
    "ymail": "yahoo",
    "rocketmail": "yahoo",
    "gmail": "gmail",
    "googlemail": "gmail",
    "aol": "aol",
}


def provider_for(address: str) -> str | None:
    """The preset key for an email address's domain, or None for a domain without a preset."""
    domain = address.rpartition("@")[2].strip().lower()
    if not domain:
        return None
    return DOMAINS.get(domain) or FIRST_LABELS.get(domain.split(".")[0])


def mail_server(address: str, settings: EnvSettings | None = None) -> MailServer:
    """The servers for this account: the preset for its domain, with any EMAIL_SMTP_* / EMAIL_IMAP_* overrides."""
    s = settings or get_settings()
    key = provider_for(address)
    base = PRESETS.get(key) if key else None
    if base is None:
        if not (s.email_smtp_host and s.email_imap_host):
            domain = address.rpartition("@")[2] or "(no address)"
            raise EmailConfigError(
                f"No mail server preset for {domain} (presets: Yahoo, Gmail, AOL, iCloud, Zoho, Fastmail); "
                "set EMAIL_SMTP_HOST and EMAIL_IMAP_HOST (and ports) in .env."
            )
        base = MailServer(address.rpartition("@")[2] or "custom", "", 587, "starttls", "", 993)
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
