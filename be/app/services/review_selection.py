from sqlalchemy import Select

from app.models import Point, Review, ReviewSentiment, Source
from app.schemas.review_selection import ReviewSelection
from app.scope import OrgScope

# Те же пробельные символы, что учитывает str.strip(), независимо от локали БД.
TEXT_WHITESPACE = (
    " \t\n\r\v\f\x1c\x1d\x1e\x1f\x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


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
