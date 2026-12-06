from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, ValidationInfo, field_validator
from pydantic_core import PydanticCustomError

from app.schemas.review_selection import CalendarDate, ReviewSelectionParams

SentimentLabel = Literal["positive", "neutral", "negative"]
ReviewSort = Literal["date", "-date", "rating", "-rating"]
ReviewAnalysisStatus = Literal["pending", "done", "skipped", "error"]


class ReviewListParams(ReviewSelectionParams):
    chart_date_from: CalendarDate | None = None
    chart_date_to: CalendarDate | None = Field(default=None, validate_default=True)
    sentiment: SentimentLabel | None = None
    sort: ReviewSort = "-date"
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

    @field_validator("chart_date_to")
    @classmethod
    def _validate_chart_period(cls, date_to: date | None, info: ValidationInfo) -> date | None:
        if "chart_date_from" not in info.data:
            return date_to
        date_from = info.data["chart_date_from"]
        if (date_from is None) != (date_to is None):
            raise PydanticCustomError("invalid_value", "Укажите обе границы интервала графика")
        if date_from is not None and date_to is not None and date_to < date_from:
            raise PydanticCustomError("invalid_value", "Конец интервала графика раньше начала")
        return date_to


class ReviewPoint(BaseModel):
    id: UUID
    name: str
    address: str


class ReviewSource(BaseModel):
    id: UUID
    name: str
    kind: Literal["csv", "parser"]
    platform: str | None
    url: str | None


class ReviewOut(BaseModel):
    id: UUID
    date: date
    text: str | None
    rating: float | None
    point: ReviewPoint
    source: ReviewSource
    sentiment: SentimentLabel | None
    analysis_status: ReviewAnalysisStatus
    external_id: str | None
    url: str | None


class ReviewList(BaseModel):
    items: list[ReviewOut]
    total: int
    limit: int
    offset: int
