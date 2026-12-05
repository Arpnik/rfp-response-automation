from pydantic import BaseModel


class ShipperDecisionResponse(BaseModel):
    rfp_ref: str
    shipper_id: int | None
    action: str
    rfp_status: str
