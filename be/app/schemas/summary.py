from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.review_selection import ReviewSelection


class SummaryQuote(BaseModel):
    review_id: UUID
    text: str = Field(pattern=r"\S")


class SummaryPoint(BaseModel):
    text: str = Field(pattern=r"\S")
    method: Literal["generated", "extractive"]
    review_count: int = Field(ge=1)
    quotes: list[SummaryQuote] = Field(min_length=1, max_length=2)


class SummaryResult(BaseModel):
    status: Literal["ok", "insufficient_data"]
    reason: Literal["no_text_reviews"] | None
    model_version: str | None
    text_count: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    small_sample: bool
    conclusion: str = Field(pattern=r"\S")
    praise: list[SummaryPoint] = Field(max_length=3)
    complaints: list[SummaryPoint] = Field(max_length=3)


class ReviewSummary(SummaryResult):
    filters: ReviewSelection
    generated_at: datetime
    total: int = Field(ge=0)
    omitted_count: int = Field(ge=0)
