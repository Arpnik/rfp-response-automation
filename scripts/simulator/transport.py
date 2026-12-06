"""Two ways to deliver a scenario: a real mailbox (the pricing account, over SMTP), or inject through the backend."""

import base64
import secrets
from dataclasses import dataclass

from ai_workflows.integrations.email.client import SmtpSender
from models.config.settings import get_settings
from models.domain.email import AttachmentData, OutboundEmail
from scripts.simulator.context import Api

DISPLAY = {"pricing": "Pricing Team", "shipper": "Maya Chen (Acme Shipping)", "other": "Deals Weekly"}


@dataclass
class Message:
    sender: str  # pricing | shipper | other
    from_address: str
    subject: str
    body: str
    attachment: tuple[str, str, bytes] | None
    auth: dict[str, str]


# Only the pricing team has a mailbox in .env: the app sends pricing requests to it. Shippers and other
# senders are discovered from the app inbox, so the simulator plays them through injection only.
MAILBOX_ROLES = {"pricing"}


def account(role: str) -> tuple[str, str]:
    s = get_settings()
    return (s.pricing_email, s.pricing_email_password) if role in MAILBOX_ROLES else ("", "")


def mailbox_ready(role: str) -> bool:
    addr, pw = account(role)
    return bool(addr and pw and get_settings().app_email)


def default_address(role: str, api: Api, unknown: bool = False, colleague: bool = False) -> str:
    """The address an injected email claims to come from."""
    if role == "pricing":
        addr = api.get("/config").get("pricing_email")
        if not addr:
            raise RuntimeError(
                "Set PRICING_EMAIL in .env (an address is enough for inject mode) and restart "
                "the backend; pricing replies are only trusted from that address (D10)."
            )
        return addr
    if role == "shipper" and colleague:
        return "logistics@acme-shipping.example"  # same company domain as Maya, a different person
    if role == "shipper" and not unknown:
        return "maya.chen@acme-shipping.example"
    return f"rfq-{secrets.token_hex(2)}@unknown-freight.example" if unknown else "news@deals-weekly.example"


def send_email(m: Message) -> str:
    addr, pw = account(m.sender)
    to = get_settings().app_email
    atts = (
        [AttachmentData(file_name=m.attachment[0], content_type=m.attachment[1], content=m.attachment[2])]
        if m.attachment
        else []
    )
    mid, _ = SmtpSender(addr, pw, DISPLAY[m.sender]).send(
        OutboundEmail(to=to, subject=m.subject, body=m.body, attachments=atts)
    )
    return mid


def send_inject(m: Message, api: Api) -> str:
    body = {
        "from_address": m.from_address,
        "from_name": DISPLAY[m.sender],
        "subject": m.subject,
        "body_text": m.body,
        "spf": m.auth.get("spf", "pass"),
        "dkim": m.auth.get("dkim", "pass"),
        "dmarc": m.auth.get("dmarc", "pass"),
        "spam_verdict": m.auth.get("spam"),
        "attachments": [
            {
                "file_name": m.attachment[0],
                "content_type": m.attachment[1],
                "content_b64": base64.b64encode(m.attachment[2]).decode(),
            }
        ]
        if m.attachment
        else [],
    }
    return api.post("/dev/inject-email", body)["message_id"]
