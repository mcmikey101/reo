from datetime import date

from pydantic import BaseModel

from app.schemas.forecast import DashboardForecast
from app.schemas.imports import SentimentCounts
from app.schemas.review_selection import ReviewSelection


class DashboardKpis(BaseModel):
    reviews_count: int
    processed_reviews_count: int
    satisfaction_index: float | None
    average_rating: float | None
    ratings_count: int
    positive_share_pct: float | None
    negative_share_pct: float | None


class DashboardWeek(BaseModel):
    week_start: date
    processed_reviews_count: int
    score_sum: float


class Dashboard(BaseModel):
    filters: ReviewSelection
    kpis: DashboardKpis
    sentiment_counts: SentimentCounts
    weekly: list[DashboardWeek]
    forecast: DashboardForecast
