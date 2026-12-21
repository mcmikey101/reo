from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.review_selection import ReviewSelection
from app.schemas.reviews import ReviewListParams

PROBLEMS_REVIEW_LIMIT = 1_000

ProblemsReason = Literal[
    "empty_selection", "too_few_reviews", "no_similar_reviews", "too_many_reviews"
]


class ProblemWeek(BaseModel):
    week_start: date
    review_count: int


class ProblemGroup(BaseModel):
    name: str
    review_count: int
    share_pct: float
    weekly: list[ProblemWeek]
    review_ids: list[UUID]


class DashboardProblems(BaseModel):
    filters: ReviewSelection
    status: Literal["ok", "insufficient_data", "limit_exceeded"]
    reason: ProblemsReason | None
    message: str | None
    total: int
    eligible_count: int
    model_version: str | None = None
    groups: list[ProblemGroup] = Field(default_factory=list)


class ProblemReviewsParams(ReviewListParams):
    model_config = ConfigDict(extra="forbid")

    review_ids: list[UUID] = Field(min_length=1, max_length=PROBLEMS_REVIEW_LIMIT)
