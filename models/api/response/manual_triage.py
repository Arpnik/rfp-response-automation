from pydantic import BaseModel


class ManualTriageResponse(BaseModel):
    email_id: int
    label: str
    reference: str | None
    thread_ref: str | None
    rfp_started: str | None = None
