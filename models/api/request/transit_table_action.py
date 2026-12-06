from pydantic import BaseModel


class TransitTableActionRequest(BaseModel):
    """Invalidate or re-validate one uploaded transit-table file (all of its flights)."""

    valid: bool
    changed_by: str
