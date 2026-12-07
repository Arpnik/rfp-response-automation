from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ImportJobResponse(BaseModel):
    id: int
    dataset: str
    source: str
    file_name: str
    file_hash: str
    sheet_name: str | None
    available_sheets: list[str]
    headers: list[str]
    sample_rows: list[list[Any]]
    mapping: dict[str, str | None]
    mapping_methods: dict[str, str]
    mapping_confidence: dict[str, float]
    mapping_reasoning: dict[str, str]
    canonical_fields: list[str]
    threshold_used: float
    status: str
    row_count: int
    valid_row_count: int
    validation_errors: list[dict[str, Any]]
    created_at: datetime
    rfp_ref: str | None = None
    source_text: str | None = None
    extraction: dict[str, Any] | None = None
    flights_loaded: int | None = None
