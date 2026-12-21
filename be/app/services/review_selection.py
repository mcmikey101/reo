from sqlalchemy import Select

from app.models import Point, Review, ReviewSentiment, Source
from app.schemas.review_selection import ReviewSelection
from app.scope import OrgScope


def select_org_reviews(scope: OrgScope) -> Select[tuple[Point]]:
    return (
        scope.select(Point)
        .join(Source, Source.point_id == Point.id)
        .join(Review, Review.source_id == Source.id)
        .outerjoin(ReviewSentiment, ReviewSentiment.review_id == Review.id)
    )


def select_reviews(scope: OrgScope, selection: ReviewSelection) -> Select[tuple[Point]]:
    statement = select_org_reviews(scope).where(
        Review.date.between(selection.date_from, selection.date_to)
    )
    if selection.point_ids:
        statement = statement.where(Point.id.in_(selection.point_ids))
    if selection.source_ids:
        statement = statement.where(Source.id.in_(selection.source_ids))
    return statement
