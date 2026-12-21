from collections import Counter
from datetime import timedelta

from sqlalchemy import case, func

from app.clients.ml import SENTIMENT_TEXT_LIMIT, ProblemsReview, get_problems
from app.config import get_settings
from app.models import Review, ReviewSentiment
from app.schemas.problems import (
    PROBLEMS_REVIEW_LIMIT,
    DashboardProblems,
    ProblemGroup,
    ProblemsReason,
    ProblemWeek,
)
from app.schemas.review_selection import ReviewSelectionParams
from app.scope import OrgScope
from app.services.review_selection import TEXT_WHITESPACE, select_reviews

MESSAGES = {
    "empty_selection": "За выбранный период и по выбранным фильтрам отзывов нет.",
    "too_few_reviews": "Для поиска групп нужны хотя бы два отрицательных отзыва с текстом.",
    "no_similar_reviews": "В выборке не найдено достаточно похожих жалоб для группы.",
    "too_many_reviews": (
        f"Для группировки доступно до {PROBLEMS_REVIEW_LIMIT} отрицательных отзывов с текстом. "
        "Уменьшите период или уточните фильтры."
    ),
}


def build_problems(scope: OrgScope, params: ReviewSelectionParams) -> DashboardProblems:
    selection = params.resolve_selection()
    text = func.left(Review.text, SENTIMENT_TEXT_LIMIT)
    eligible = (
        (ReviewSentiment.status == "done")
        & (ReviewSentiment.label == "negative")
        & (func.btrim(text, TEXT_WHITESPACE) != "")
    )
    # Счётчики до LIMIT дают размер всей выборки и число отзывов для ML из одного снимка.
    statement = (
        select_reviews(scope, selection)
        .with_only_columns(
            Review.id,
            Review.date,
            case((eligible, text)).label("text"),
            func.count().over().label("total"),
            func.count().filter(eligible).over().label("eligible_count"),
        )
        .order_by(eligible.desc().nulls_last(), Review.id)
        .limit(PROBLEMS_REVIEW_LIMIT)
    )
    rows = scope.db.execute(statement).all()
    scope.db.rollback()

    total = rows[0].total if rows else 0
    eligible_count = rows[0].eligible_count if rows else 0
    if eligible_count < 2 or eligible_count > PROBLEMS_REVIEW_LIMIT:
        reason: ProblemsReason
        if not total:
            reason = "empty_selection"
        elif eligible_count < 2:
            reason = "too_few_reviews"
        else:
            reason = "too_many_reviews"
        return DashboardProblems(
            filters=selection,
            status="limit_exceeded" if reason == "too_many_reviews" else "insufficient_data",
            reason=reason,
            message=MESSAGES[reason],
            total=total,
            eligible_count=eligible_count,
        )

    reviews: list[ProblemsReview] = []
    week_by_id = {}
    for row in rows:
        if row.text is None:
            continue
        review_id = str(row.id)
        reviews.append({"id": review_id, "text": row.text})
        week_by_id[review_id] = row.date - timedelta(days=row.date.weekday())

    result = get_problems(get_settings().ml_url, reviews)
    groups = []
    for group in result.groups:
        weekly_counts = Counter(week_by_id[review_id] for review_id in group.review_ids)
        groups.append(
            ProblemGroup(
                name=group.name,
                review_count=len(group.review_ids),
                share_pct=100 * len(group.review_ids) / total,
                weekly=[
                    ProblemWeek(week_start=week, review_count=count)
                    for week, count in sorted(weekly_counts.items())
                ],
                review_ids=group.review_ids,
            )
        )

    return DashboardProblems(
        filters=selection,
        status=result.status,
        reason=result.reason,
        message=MESSAGES[result.reason] if result.reason else None,
        total=total,
        eligible_count=eligible_count,
        model_version=result.model_version,
        groups=groups,
    )
