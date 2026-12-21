from datetime import UTC, datetime

from sqlalchemy import case, func

from app.clients.ml import SUMMARY_REVIEW_LIMIT, SUMMARY_TEXT_LIMIT, SummaryReview, get_summary
from app.config import get_settings
from app.models import Review, ReviewSentiment
from app.schemas.review_selection import ReviewSelectionParams
from app.schemas.summary import ReviewSummary, SummaryResult
from app.scope import OrgScope
from app.services.review_selection import select_reviews

# Те же пробельные символы, что учитывает str.strip() в ML, независимо от локали БД.
TEXT_WHITESPACE = (
    " \t\n\r\v\f\x1c\x1d\x1e\x1f\x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


def build_summary(scope: OrgScope, params: ReviewSelectionParams) -> ReviewSummary:
    selection = params.resolve_selection()
    review_text = func.left(Review.text, SUMMARY_TEXT_LIMIT)
    has_text = func.coalesce(func.btrim(review_text, TEXT_WHITESPACE) != "", False)
    done = ReviewSentiment.status == "done"
    has_label = ReviewSentiment.label.in_(("positive", "neutral", "negative"))
    # Оконные счётчики охватывают всю выборку до LIMIT, включая отзывы без текста.
    statement = (
        select_reviews(scope, selection)
        .with_only_columns(
            Review.id,
            case((has_text, review_text)).label("text"),
            case((done & has_label, ReviewSentiment.label)).label("label"),
            func.count().over().label("total"),
            func.count().filter(has_text).over().label("eligible_count"),
        )
        .order_by(has_text.desc(), Review.date.desc(), Review.id)
        .limit(SUMMARY_REVIEW_LIMIT)
    )
    rows = scope.db.execute(statement).all()
    # Освобождаем соединение до ожидания ответа ML.
    scope.db.rollback()

    total = rows[0].total if rows else 0
    eligible_count = rows[0].eligible_count if rows else 0
    reviews: list[SummaryReview] = [
        {"id": str(row.id), "text": row.text, "label": row.label}
        for row in rows
        if row.text is not None
    ]
    result: SummaryResult
    if reviews:
        result = get_summary(get_settings().ml_url, reviews)
    else:
        result = SummaryResult(
            status="insufficient_data",
            reason="no_text_reviews",
            model_version=None,
            text_count=0,
            excluded_count=total,
            small_sample=False,
            conclusion="Недостаточно текстовых данных для суммаризации.",
            praise=[],
            complaints=[],
        )
    return ReviewSummary(
        **result.model_dump(exclude={"excluded_count"}),
        filters=selection,
        generated_at=datetime.now(UTC),
        total=total,
        excluded_count=total - eligible_count,
        omitted_count=eligible_count - len(reviews),
    )
