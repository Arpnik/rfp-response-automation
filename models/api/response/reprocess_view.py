from pydantic import BaseModel


class ReprocessView(BaseModel):
    """Whether a handled pricing or shipper reply can be read again now, and if not, why."""

    allowed: bool
    reason: str | None = None
