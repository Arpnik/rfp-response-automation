from pydantic import BaseModel


class ReprocessEmailRequest(BaseModel):
    reviewer: str
