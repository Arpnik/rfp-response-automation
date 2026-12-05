from pydantic import BaseModel


class IngestRfpRequest(BaseModel):
    """Start an RFP run from an uploaded lane file."""

    import_job_id: int
    sender_address: str
    sender_name: str | None = None
    subject: str = "Uploaded RFP"
    notes: str = ""
