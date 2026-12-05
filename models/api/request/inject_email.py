from pydantic import BaseModel


class InjectAttachment(BaseModel):
    file_name: str
    content_type: str = "application/octet-stream"
    content_b64: str


class InjectEmailRequest(BaseModel):
    """A simulated inbound email, processed exactly like one fetched over IMAP (design §8.8)."""

    from_address: str
    from_name: str | None = None
    subject: str
    body_text: str
    attachments: list[InjectAttachment] = []
    in_reply_to: str | None = None
    spf: str | None = "pass"
    dkim: str | None = "pass"
    dmarc: str | None = "pass"
    spam_verdict: str | None = None
