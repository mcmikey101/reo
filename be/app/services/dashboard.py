from datetime import date
from math import fsum

from sqlalchemy import Date, DateTime, cast, func

from app.models import Review, ReviewSentiment
from app.schemas.dashboard import Dashboard, DashboardKpis, DashboardWeek
from app.schemas.forecast import ForecastPeriod, ForecastRequest
from app.schemas.imports import SentimentCounts
from app.schemas.review_selection import ReviewSelectionParams
from app.scope import OrgScope
from app.services.dashboard_forecast import get_dashboard_forecast
from app.services.review_selection import select_reviews
from app.services.sentiment import satisfaction_index

MIN_FORECAST_WEEKS = 12


def _monday_ordinal(day: date) -> int:
    return day.toordinal() - day.weekday()


def get_dashboard(scope: OrgScope, params: ReviewSelectionParams) -> Dashboard:
    selection = params.resolve_selection()
    first_monday = _monday_ordinal(selection.date_from)
    latest_monday = _monday_ordinal(selection.date_to)
    oldest_monday = max(1, latest_monday - 7 * (MIN_FORECAST_WEEKS - 1))
    history_start = (
        date.fromordinal(oldest_monday) if first_monday > oldest_monday else selection.date_from
    )
    history_selection = selection.model_copy(update={"date_from": history_start})

    review_timestamp = cast(Review.date, DateTime)
    week_start = cast(func.date_trunc("week", review_timestamp), Date).label("week_start")
    done = ReviewSentiment.status == "done"
    visible = Review.date >= selection.date_from
    # Один запрос даёт оба ряда из одного снимка данных, включая неполную первую неделю.
    statement = (
        select_reviews(scope, history_selection)
        .with_only_columns(
            week_start,
            func.count().filter(visible).label("reviews_count"),
            func.count(Review.rating).filter(visible).label("ratings_count"),
            func.coalesce(func.sum(Review.rating).filter(visible), 0.0).label("rating_sum"),
            func.count(ReviewSentiment.score)
            .filter(visible, done)
            .label("processed_reviews_count"),
            func.coalesce(func.sum(ReviewSentiment.score).filter(visible, done), 0.0).label(
                "score_sum"
            ),
            func.count()
            .filter(visible, done, ReviewSentiment.label == "positive")
            .label("positive"),
            func.count().filter(visible, done, ReviewSentiment.label == "neutral").label("neutral"),
            func.count()
            .filter(visible, done, ReviewSentiment.label == "negative")
            .label("negative"),
            func.count(ReviewSentiment.score).filter(done).label("forecast_count"),
            func.coalesce(func.sum(ReviewSentiment.score).filter(done), 0.0).label(
                "forecast_score_sum"
            ),
            maintain_column_froms=True,
        )
        .group_by("week_start")
    )

    rows = scope.db.execute(statement).all()
    # Завершаем транзакцию чтения, чтобы ожидание ML не занимало соединение с БД.
    scope.db.rollback()
    sentiment_counts = SentimentCounts(
        positive=sum(row.positive for row in rows),
        neutral=sum(row.neutral for row in rows),
        negative=sum(row.negative for row in rows),
    )
    labeled_count = sentiment_counts.positive + sentiment_counts.neutral + sentiment_counts.negative
    processed_count = sum(row.processed_reviews_count for row in rows)
    ratings_count = sum(row.ratings_count for row in rows)
    mean_score = fsum(row.score_sum for row in rows) / processed_count if processed_count else None
    kpis = DashboardKpis(
        reviews_count=sum(row.reviews_count for row in rows),
        processed_reviews_count=processed_count,
        satisfaction_index=satisfaction_index(mean_score),
        average_rating=(
            fsum(row.rating_sum for row in rows) / ratings_count if ratings_count else None
        ),
        ratings_count=ratings_count,
        positive_share_pct=(
            100 * sentiment_counts.positive / labeled_count if labeled_count else None
        ),
        negative_share_pct=(
            100 * sentiment_counts.negative / labeled_count if labeled_count else None
        ),
    )

    by_week = {row.week_start: row for row in rows}
    weekly = []
    series = []
    for ordinal in range(_monday_ordinal(history_start), latest_monday + 1, 7):
        monday = date.fromordinal(ordinal)
        row = by_week.get(monday)
        series.append(
            ForecastPeriod(
                period=monday,
                n=row.forecast_count if row else 0,
                score_sum=row.forecast_score_sum if row else 0.0,
            )
        )
        if ordinal >= first_monday:
            weekly.append(
                DashboardWeek(
                    week_start=monday,
                    processed_reviews_count=row.processed_reviews_count if row else 0,
                    score_sum=row.score_sum if row else 0.0,
                )
            )

    return Dashboard(
        filters=selection,
        kpis=kpis,
        sentiment_counts=sentiment_counts,
        weekly=weekly,
        forecast=get_dashboard_forecast(
            scope.organization_id, selection, weekly, ForecastRequest(series=tuple(series))
        ),
    )
