from datetime import datetime

from pydantic import BaseModel


class ShipperView(BaseModel):
    id: int
    name: str
    company: str | None
    status: str
    approved_by: str | None
    approved_at: datetime | None
    addresses: list[dict]


class ShipperListResponse(BaseModel):
    items: list[ShipperView]
