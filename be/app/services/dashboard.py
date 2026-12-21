from collections.abc import Sequence
from datetime import date
from math import fsum

from sqlalchemy import ColumnElement, Date, DateTime, Row, and_, cast, func, or_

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
WEEK_START = cast(func.date_trunc("week", cast(Review.date, DateTime)), Date).label("week_start")
SENTIMENT_DONE = ReviewSentiment.status == "done"


def dashboard_metric_columns(*conditions: ColumnElement[bool]):
    return (
        func.count().filter(*conditions).label("reviews_count"),
        func.count(Review.rating).filter(*conditions).label("ratings_count"),
        func.coalesce(func.sum(Review.rating).filter(*conditions), 0.0).label("rating_sum"),
        func.count(ReviewSentiment.score)
        .filter(*conditions, SENTIMENT_DONE)
        .label("processed_reviews_count"),
        func.coalesce(
            func.sum(ReviewSentiment.score).filter(*conditions, SENTIMENT_DONE), 0.0
        ).label("score_sum"),
        *(
            func.count()
            .filter(*conditions, SENTIMENT_DONE, ReviewSentiment.label == label)
            .label(label)
            for label in ("positive", "neutral", "negative")
        ),
    )


def summarize_dashboard_metrics(rows: Sequence[Row]) -> tuple[DashboardKpis, SentimentCounts]:
    sentiment = SentimentCounts(
        positive=sum(row.positive for row in rows),
        neutral=sum(row.neutral for row in rows),
        negative=sum(row.negative for row in rows),
    )
    labeled_count = sentiment.positive + sentiment.neutral + sentiment.negative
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
        positive_share_pct=100 * sentiment.positive / labeled_count if labeled_count else None,
        negative_share_pct=100 * sentiment.negative / labeled_count if labeled_count else None,
    )
    return kpis, sentiment


def monday_ordinal(day: date) -> int:
    return day.toordinal() - day.weekday()


def _extend_forecast_history(
    history_start: date, latest_monday: date, populated_weeks: list[date]
) -> date:
    for populated_count, week in enumerate(populated_weeks, 1):
        if week < history_start:
            calendar_weeks = (latest_monday - week).days // 7 + 1
            # ML считает ряд слишком разреженным, если больше половины недель пустые.
            if 2 * populated_count < calendar_weeks:
                continue
            history_start = week
        if populated_count >= MIN_FORECAST_WEEKS:
            break
    return history_start


def get_dashboard(scope: OrgScope, params: ReviewSelectionParams) -> Dashboard:
    selection = params.resolve_selection()
    first_monday = monday_ordinal(selection.date_from)
    latest_monday = monday_ordinal(selection.date_to)
    oldest_monday = latest_monday - 7 * (MIN_FORECAST_WEEKS - 1)
    short_period = first_monday > oldest_monday
    history_start = date.fromordinal(max(1, oldest_monday)) if short_period else selection.date_from
    history_selection = (
        selection.model_copy(update={"date_from": date.min}) if short_period else selection
    )

    visible = Review.date >= selection.date_from
    # Один запрос даёт оба ряда из одного снимка данных, включая неполную первую неделю.
    statement = (
        select_reviews(scope, history_selection)
        .with_only_columns(
            WEEK_START,
            *dashboard_metric_columns(visible),
            func.count(ReviewSentiment.score).filter(SENTIMENT_DONE).label("forecast_count"),
            func.coalesce(func.sum(ReviewSentiment.score).filter(SENTIMENT_DONE), 0.0).label(
                "forecast_score_sum"
            ),
            maintain_column_froms=True,
        )
        .group_by("week_start")
    )
    if short_period:
        statement = statement.where(
            or_(
                Review.date >= history_start,
                and_(SENTIMENT_DONE, ReviewSentiment.score.is_not(None)),
            )
        ).order_by(WEEK_START.desc())

    rows = scope.db.execute(statement).all()
    # Завершаем транзакцию чтения, чтобы ожидание ML не занимало соединение с БД.
    scope.db.rollback()
    if short_period:
        history_start = _extend_forecast_history(
            history_start,
            date.fromordinal(latest_monday),
            [row.week_start for row in rows if row.forecast_count],
        )
    kpis, sentiment_counts = summarize_dashboard_metrics(rows)

    by_week = {row.week_start: row for row in rows}
    weekly = []
    series = []
    for ordinal in range(monday_ordinal(history_start), latest_monday + 1, 7):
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
