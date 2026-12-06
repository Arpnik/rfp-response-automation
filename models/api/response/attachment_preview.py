from typing import Any

from pydantic import BaseModel


class AttachmentPreviewResponse(BaseModel):
    """The first rows of a CSV or Excel attachment, for viewing it in the app."""

    attachment_id: int
    file_name: str
    sheets: list[str]  # Excel sheet names; empty for CSV
    sheet: str | None
    headers: list[str]
    rows: list[list[Any]]
    total_rows: int
