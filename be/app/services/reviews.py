from uuid import UUID

from sqlalchemy import func

from app.errors import NotFoundError
from app.models import Point, Review, ReviewSentiment, Source
from app.schemas.reviews import ReviewList, ReviewListParams, ReviewOut, ReviewPoint, ReviewSource
from app.scope import OrgScope
from app.services.review_selection import select_org_reviews, select_reviews


def _review_out(
    review: Review, point: Point, source: Source, analysis: ReviewSentiment | None
) -> ReviewOut:
    return ReviewOut(
        id=review.id,
        date=review.date,
        text=review.text,
        rating=review.rating,
        point=ReviewPoint.model_validate(point, from_attributes=True),
        source=ReviewSource.model_validate(source, from_attributes=True),
        sentiment=analysis.label if analysis is not None and analysis.status == "done" else None,
        analysis_status=analysis.status if analysis is not None else "pending",
        external_id=review.external_id,
        url=review.url,
    )


def list_reviews(
    scope: OrgScope, params: ReviewListParams, *, review_ids: list[UUID] | None = None
) -> ReviewList:
    statement = select_reviews(scope, params.resolve_selection())
    if review_ids is not None:
        statement = statement.where(Review.id.in_(review_ids))
    if params.chart_date_from is not None and params.chart_date_to is not None:
        statement = statement.where(
            Review.date.between(params.chart_date_from, params.chart_date_to)
        )
    if params.sentiment is not None:
        statement = statement.where(
            ReviewSentiment.status == "done", ReviewSentiment.label == params.sentiment
        )

    total = scope.db.scalar(statement.with_only_columns(func.count(), maintain_column_froms=True))
    if total is None or params.offset >= total:
        return ReviewList(items=[], total=total or 0, limit=params.limit, offset=params.offset)

    column = Review.rating if params.sort.endswith("rating") else Review.date
    order = column.desc() if params.sort.startswith("-") else column.asc()
    page = (
        statement.with_only_columns(Review, Point, Source, ReviewSentiment)
        .order_by(order.nulls_last(), Review.id)
        .offset(params.offset)
        .limit(params.limit)
    )
    items = [_review_out(*row) for row in scope.db.execute(page)]
    return ReviewList(items=items, total=total, limit=params.limit, offset=params.offset)


def get_review(scope: OrgScope, review_id: UUID) -> ReviewOut:
    statement = (
        select_org_reviews(scope)
        .with_only_columns(Review, Point, Source, ReviewSentiment)
        .where(Review.id == review_id)
    )
    row = scope.db.execute(statement).one_or_none()
    if row is None:
        raise NotFoundError("Отзыв не найден")
    return _review_out(*row)
