"""Base type for every LLM output (design §7.2)."""

from pydantic import BaseModel, Field


class EvidenceSpan(BaseModel):
    """An exact span of source text that supports a decision."""

    source_id: str = Field(description="ID of the source: an email Message-ID, a file name, or a lane reference.")
    quote: str = Field(description="The exact text copied from the source, word for word.")
    start: int | None = Field(default=None, description="Character offset where the quote starts, if known.")
    end: int | None = Field(default=None, description="Character offset where the quote ends, if known.")
    cell: str | None = Field(default=None, description="Spreadsheet cell or row/column, for file sources.")


class LlmDecision(BaseModel):
    """Every LLM output class extends this."""

    confidence: float = Field(ge=0.0, le=1.0, description="How sure you are of this result, from 0 to 1.")
    reasoning: str = Field(description="A short explanation of why this result was chosen.")
    evidence: list[EvidenceSpan] = Field(
        default_factory=list, description="Exact spans from the source text that led to this result."
    )
