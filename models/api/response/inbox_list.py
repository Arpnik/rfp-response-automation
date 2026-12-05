from datetime import datetime

from pydantic import BaseModel


class InboxSummary(BaseModel):
    id: int
    message_id: str
    from_address: str
    from_name: str | None
    subject: str
    received_at: datetime | None
    label: str | None
    method: str | None
    confidence: float | None
    review_reason: str | None
    thread_ref: str | None
    has_attachments: bool
    processed: bool


class InboxListResponse(BaseModel):
    items: list[InboxSummary]
    counts: dict[str, int]
    threshold: float
