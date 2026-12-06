from datetime import datetime
from typing import Any

from pydantic import BaseModel

from models.api.response.reprocess_view import ReprocessView


class TriageView(BaseModel):
    label: str
    method: str
    rule: str | None
    confidence: float | None
    threshold_used: float
    reasoning: str
    evidence: list[dict[str, Any]]
    review_reason: str | None
    linked_reference: str | None
    decided_by: str
    is_current: bool
    created_at: datetime


class AttachmentView(BaseModel):
    id: int
    file_name: str
    content_type: str | None
    import_job_id: int | None


class ReferenceOption(BaseModel):
    ref: str
    kind: str
    rfp_ref: str | None
    description: str


class InboxItemResponse(BaseModel):
    id: int
    message_id: str
    direction: str
    from_address: str
    from_name: str | None
    to_address: str
    subject: str
    body_text: str
    raw_headers: dict[str, str]
    received_at: datetime | None
    spf: str | None
    dkim: str | None
    dmarc: str | None
    spam_verdict: str | None
    thread_ref: str | None
    label: str | None = None  # current label
    processed: bool = False  # the workflow has read it (a reply can then be reprocessed)
    reprocess: ReprocessView | None = None  # set for received pricing and shipper replies
    attachments: list[AttachmentView]
    triage: list[TriageView]
    open_review_reasons: list[str]
    threshold: float
    reference_options: list[ReferenceOption]
