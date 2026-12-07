"""Email domain objects used by the email integration."""

from datetime import datetime

from pydantic import BaseModel, Field


class AttachmentData(BaseModel):
    file_name: str
    content_type: str = "application/octet-stream"
    content: bytes


class OutboundEmail(BaseModel):
    to: str
    subject: str
    body: str  # plain-text copy
    html: str | None = None  # the HTML version (body markup only; the outbox wraps and styles it)
    attachments: list[AttachmentData] = Field(default_factory=list)
    in_reply_to: str | None = None
    references: list[str] = Field(default_factory=list)
    reference_headers: dict[str, str] = Field(default_factory=dict)  # e.g. {"X-RFP-Ref": "RFP-7Q2K-L03"}


class InboundEmail(BaseModel):
    message_id: str
    in_reply_to: str | None = None
    references: str | None = None
    from_address: str
    from_name: str | None = None
    to_address: str = ""
    subject: str = ""
    body_text: str = ""
    raw_headers: dict[str, str] = Field(default_factory=dict)
    raw_source: bytes = b""
    received_at: datetime | None = None
    attachments: list[AttachmentData] = Field(default_factory=list)
    spf: str | None = None
    dkim: str | None = None
    dmarc: str | None = None
    spam_verdict: str | None = None
    folder: str = "INBOX"
