from pydantic import BaseModel


class MappingDecisionRequest(BaseModel):
    """Confirm or correct an import's column mapping, choose its sheet, or reject the file."""

    reviewer: str
    sheet: str | None = None  # for a workbook waiting on sheet choice
    mapping: dict[str, str | None] | None = None  # source header -> canonical field (None = ignore column)
    reject: bool = False
