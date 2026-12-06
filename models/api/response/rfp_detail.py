from typing import Any

from pydantic import BaseModel

from models.api.response.checkpoint import CheckpointResponse
from models.api.response.inbox_item import AttachmentView
from models.api.response.proposal import ProposalResponse
from models.api.response.rfp import RfpResponse


class LaneSummary(BaseModel):
    id: int
    seq: int
    lane_ref: str | None
    origin: str
    destination: str
    tons: float
    max_transit_days: int
    services: list[str]
    requirements_notes: str | None
    status: str
    route: str | None
    transit_days: int | None
    services_unmet: list[str]
    price_per_ton: float | None
    price_state: str  # none | priced | unclear


class RfpDetailResponse(BaseModel):
    rfp: RfpResponse
    raw_text: str
    lanes: list[LaneSummary]
    checkpoints: list[CheckpointResponse]
    proposal: ProposalResponse | None
    pricing: dict[str, Any]
    import_job_id: int | None
    attachments: list[AttachmentView] = []  # files on the shipper's original email
    graph: dict[str, Any]
