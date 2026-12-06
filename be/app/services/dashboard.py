from datetime import date
from math import fsum

from sqlalchemy import Date, DateTime, cast, func

from app.models import Review, ReviewSentiment
from app.schemas.dashboard import Dashboard, DashboardKpis, DashboardWeek
from app.schemas.imports import SentimentCounts
from app.schemas.review_selection import ReviewSelectionParams
from app.scope import OrgScope
from app.services.review_selection import select_reviews
from app.services.sentiment import satisfaction_index


def get_dashboard(scope: OrgScope, params: ReviewSelectionParams) -> Dashboard:
    selection = params.resolve_selection()
    review_timestamp = cast(Review.date, DateTime)
    week_start = cast(func.date_trunc("week", review_timestamp), Date).label("week_start")
    done = ReviewSentiment.status == "done"
    statement = (
        select_reviews(scope, selection)
        .with_only_columns(
            week_start,
            func.count().label("reviews_count"),
            func.count(Review.rating).label("ratings_count"),
            func.coalesce(func.sum(Review.rating), 0.0).label("rating_sum"),
            func.count(ReviewSentiment.score).filter(done).label("processed_reviews_count"),
            func.coalesce(func.sum(ReviewSentiment.score).filter(done), 0.0).label("score_sum"),
            func.count().filter(done, ReviewSentiment.label == "positive").label("positive"),
            func.count().filter(done, ReviewSentiment.label == "neutral").label("neutral"),
            func.count().filter(done, ReviewSentiment.label == "negative").label("negative"),
            maintain_column_froms=True,
        )
        .group_by("week_start")
    )

    rows = scope.db.execute(statement).all()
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
    first_monday = selection.date_from.toordinal() - selection.date_from.weekday()
    for ordinal in range(first_monday, selection.date_to.toordinal() + 1, 7):
        monday = date.fromordinal(ordinal)
        row = by_week.get(monday)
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
    )
