from pydantic import BaseModel

from models.domain.enums import EmailLabel


class ManualTriageRequest(BaseModel):
    label: EmailLabel
    reviewer: str
    reference: str | None = None  # lane, RFP, or proposal reference for pricing and shipper replies
    notes: str | None = None
