from typing import Literal

from pydantic import BaseModel


class ShipperDecisionRequest(BaseModel):
    action: Literal["approve", "link", "block"]
    reviewer: str
    shipper_id: int | None = None  # for link
    name: str | None = None
    company: str | None = None
    notes: str | None = None
