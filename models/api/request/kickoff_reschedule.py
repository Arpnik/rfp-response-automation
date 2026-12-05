from datetime import datetime

from pydantic import BaseModel


class KickoffRescheduleRequest(BaseModel):
    scheduled_for: datetime
    reviewer: str
