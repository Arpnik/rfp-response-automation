from datetime import datetime

from pydantic import BaseModel


class RfpResponse(BaseModel):
    id: int
    rfp_ref: str
    sender_address: str
    sender_name: str | None
    subject: str
    status: str
    waiting_on: str | None
    current_checkpoint: str | None
    received_at: datetime
    lane_count: int
    shipper_id: int | None
    shipper_name: str | None
    proposal_ref: str | None
    pending_checkpoints: int
