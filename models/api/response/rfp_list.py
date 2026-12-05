from pydantic import BaseModel

from models.api.response.rfp import RfpResponse


class RfpListResponse(BaseModel):
    items: list[RfpResponse]
    counts: dict[str, int]
