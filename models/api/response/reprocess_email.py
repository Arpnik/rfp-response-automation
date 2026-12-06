from pydantic import BaseModel


class ReprocessEmailResponse(BaseModel):
    email_id: int
    rfp_ref: str
    runs_now: bool  # false: queued until the workflow next waits for this kind of reply
    message: str
