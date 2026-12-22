from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, model_validator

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


class SummaryExport(ReviewSummary):
    status: Literal["ok"]
    reason: None
    generated_at: AwareDatetime
    text_count: int = Field(ge=1, le=1000)
    conclusion: str = Field(pattern=r"\S", max_length=10_000)

    @model_validator(mode="after")
    def check_summary(self) -> Self:
        if self.filters.date_from > self.filters.date_to:
            raise ValueError("Конец периода раньше начала")
        if len(self.filters.point_ids) + len(self.filters.source_ids) > 1000:
            raise ValueError("Слишком много фильтров")
        if self.total != self.text_count + self.excluded_count + self.omitted_count:
            raise ValueError("Неверное число отзывов")
        if self.small_sample != (self.text_count < 5):
            raise ValueError("Неверный признак малой выборки")
        for point in self.praise + self.complaints:
            if not len(point.quotes) <= point.review_count <= self.text_count:
                raise ValueError("Неверное число подтверждающих отзывов")
            if len(point.text) > 1000 or any(len(q.text) > 10_000 for q in point.quotes):
                raise ValueError("Слишком длинный тезис или цитата")
        return self
