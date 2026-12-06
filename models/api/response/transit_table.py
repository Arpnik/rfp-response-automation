from datetime import datetime

from pydantic import BaseModel


class TransitTableResponse(BaseModel):
    """One uploaded transit-table file and its place in the in-memory routing graph."""

    import_job_id: int
    file_name: str
    sheet_name: str | None
    uploaded_at: datetime
    source_ref: str | None
    flights: int  # flight rows from this file
    valid: bool
    flights_in_use: int  # used by routing; the rest are hidden by a newer valid file (same airport pair)
    last_changed_by: str | None = None
    last_changed_at: datetime | None = None


class TransitTablesResponse(BaseModel):
    tables: list[TransitTableResponse]  # newest first
    flights_in_graph: int
    valid_tables: int
