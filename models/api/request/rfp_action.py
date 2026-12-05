from typing import Literal

from pydantic import BaseModel


class RfpActionRequest(BaseModel):
    action: Literal["send_followup", "manual_prices", "retry"]
    reviewer: str
