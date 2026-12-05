from datetime import datetime
from typing import Any

from pydantic import BaseModel


class KickoffView(BaseModel):
    id: int
    scheduled_for: datetime
    attendees: list[str]
    ics_ref: str


class ProposalResponse(BaseModel):
    id: int
    proposal_ref: str
    status: str
    subject: str
    body: str
    sent_at: datetime | None
    last_sent_at: datetime | None
    last_reply_at: datetime | None
    days_waiting: int | None  # calendar days since our last message, while no reply has come in (§8.7)
    decided_at: datetime | None
    decision: str | None
    reason: str | None
    lanes: list[dict[str, Any]]
    kickoff: KickoffView | None
