from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from models.api.response.inbox_item import AttachmentView
from models.api.response.reprocess_view import ReprocessView

EmailKind = Literal["rfp", "pricing_request", "pricing_reply", "to_shipper", "shipper_reply", "other"]


class RfpEmailView(BaseModel):
    id: int
    direction: str  # inbound | outbound
    kind: EmailKind
    from_address: str
    from_name: str | None
    to_address: str
    subject: str
    body_text: str
    body_html: str | None = None  # outbound emails: the HTML version that was sent
    at: datetime | None  # received (inbound) or sent (outbound)
    lane_refs: list[str]  # lanes this email names or priced; empty means it concerns the whole RFP
    attachments: list[AttachmentView]
    processed: bool = False  # the workflow has read it (a reply can then be reprocessed)
    reprocess: ReprocessView | None = None  # set for received pricing and shipper replies


class RfpEmailsResponse(BaseModel):
    emails: list[RfpEmailView]
