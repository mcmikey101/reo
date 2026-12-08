"""Общий анализ тональности для CSV-импортов и источников площадки."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from app.clients.ml import (
    SENTIMENT_BATCH_SIZE,
    SENTIMENT_PADDED_TEXT_BUDGET,
    SENTIMENT_TEXT_LIMIT,
    SentimentError,
    SentimentResponse,
    SentimentReview,
    get_sentiment,
)
from app.errors import AppError, NotFoundError
from app.models import Point, Review, ReviewImport, ReviewSentiment, Source
from app.scope import OrgScope
from app.services.imports import select_import

logger = logging.getLogger(__name__)
ResultRow = dict[str, UUID | str | float | datetime | None]

# Пачка может ждать несколько попыток ML. Запас позволяет восстановить прерванный запуск.
ANALYSIS_RUN_LEASE = timedelta(minutes=15)


class AnalysisRunExpired(Exception):
    """Попытка больше не владеет запуском анализа."""


class AnalysisBusyError(AppError):
    status_code = 503
    code = "analysis_busy"
    message = "Все обработчики анализа заняты. Повторите запрос позже"


@dataclass(frozen=True)
class ImportSentimentSummary:
    done: int
    skipped: int
    error: int


def satisfaction_index(mean_score: float | None) -> float | None:
    return 50 * (1 + mean_score) if mean_score is not None else None


def analyze_import(
    scope: OrgScope,
    import_id: UUID,
    client: httpx.Client,
    *,
    renew_run: Callable[[], None] | None = None,
) -> ImportSentimentSummary:
    """Обработать отзывы без результата и ошибки. Сервис управляет транзакциями сессии."""
    target = (
        select_import(scope, import_id)
        .with_only_columns(ReviewImport.id)
        .with_for_update(read=True, key_share=True, of=ReviewImport)
    )
    return _analyze_reviews(
        scope,
        Review.import_id == import_id,
        client,
        target=target,
        missing_message="Импорт не найден",
        renew_run=renew_run,
    )


def analyze_source(
    scope: OrgScope,
    source_id: UUID,
    client: httpx.Client,
    *,
    renew_run: Callable[[], None] | None = None,
    retry_errors: bool = True,
) -> ImportSentimentSummary:
    return _analyze_reviews(
        scope,
        Review.source_id == source_id,
        client,
        target=_select_parser_source(scope, source_id).with_for_update(
            read=True, key_share=True, of=Source
        ),
        missing_message="Источник не найден",
        renew_run=renew_run,
        retry_errors=retry_errors,
    )


def _analyze_reviews(
    scope: OrgScope,
    review_filter: ColumnElement[bool],
    client: httpx.Client,
    *,
    target: Select[tuple[UUID]],
    missing_message: str,
    renew_run: Callable[[], None] | None = None,
    retry_errors: bool = True,
) -> ImportSentimentSummary:
    with scope.db.begin():
        _require_target(scope, target, missing_message)

    after: UUID | None = None
    batch_size = SENTIMENT_BATCH_SIZE
    needs_analysis: ColumnElement[bool] = ReviewSentiment.review_id.is_(None)
    if retry_errors:
        needs_analysis = or_(needs_analysis, ReviewSentiment.status == "error")
    candidates = and_(review_filter, needs_analysis)
    while True:
        with scope.db.begin():
            if renew_run is not None:
                renew_run()
            batch = _next_batch(scope, candidates, after, batch_size)
        if not batch:
            break
        # ML и паузы между попытками не держат соединение или блокировки БД.
        try:
            rows = _result_rows(get_sentiment(client, batch))
        except SentimentError as exc:
            if exc.split_batch:
                batch_size = len(batch) // 2
                logger.info(
                    "ML (%s), уменьшаем пачку с %s до %s отзывов",
                    exc.code,
                    len(batch),
                    batch_size,
                )
                continue
            logger.warning("Ошибка ML (%s), отзывов в пачке: %s", exc.code, len(batch))
            rows = [
                {"review_id": review.id, "status": "error", "reason": exc.code} for review in batch
            ]
        with scope.db.begin():
            if renew_run is not None:
                renew_run()
            # Точку могли удалить во время запроса к ML. Защищаем запись до commit.
            _require_target(scope, target, missing_message)
            _save_results(scope, rows)
        # Ошибки этой пачки остаются в БД до следующего запуска команды.
        after = batch[-1].id

    with scope.db.begin():
        _require_target(scope, target, missing_message)
        return _get_sentiment_summary(scope, review_filter)


def get_import_sentiment_summary(scope: OrgScope, import_id: UUID) -> ImportSentimentSummary:
    _require_target(
        scope,
        select_import(scope, import_id).with_only_columns(ReviewImport.id),
        "Импорт не найден",
    )
    return _get_sentiment_summary(scope, Review.import_id == import_id)


def get_source_sentiment_summary(scope: OrgScope, source_id: UUID) -> ImportSentimentSummary:
    _require_target(scope, _select_parser_source(scope, source_id), "Источник не найден")
    return _get_sentiment_summary(scope, Review.source_id == source_id)


def _select_parser_source(scope: OrgScope, source_id: UUID) -> Select[tuple[UUID]]:
    return (
        scope.select(Point)
        .join(Source, Source.point_id == Point.id)
        .with_only_columns(Source.id, maintain_column_froms=True)
        .where(Source.id == source_id, Source.kind == "parser")
    )


def _get_sentiment_summary(
    scope: OrgScope, review_filter: ColumnElement[bool]
) -> ImportSentimentSummary:
    counts = dict(
        scope.db.execute(
            select(ReviewSentiment.status, func.count())
            .join(Review, Review.id == ReviewSentiment.review_id)
            .where(review_filter)
            .group_by(ReviewSentiment.status)
        ).all()
    )
    return ImportSentimentSummary(
        counts.get("done", 0), counts.get("skipped", 0), counts.get("error", 0)
    )


def _require_target(scope: OrgScope, target: Select[tuple[UUID]], missing_message: str) -> None:
    if scope.db.scalar(target) is None:
        raise NotFoundError(missing_message)


def _next_batch(
    scope: OrgScope, review_filter: ColumnElement[bool], after: UUID | None, batch_size: int
) -> list[SentimentReview]:
    statement = (
        select(Review.id, func.left(Review.text, SENTIMENT_TEXT_LIMIT), Review.rating)
        .outerjoin(ReviewSentiment, ReviewSentiment.review_id == Review.id)
        .where(review_filter)
        .order_by(Review.id)
        .limit(batch_size)
    )
    if after is not None:
        statement = statement.where(Review.id > after)

    batch: list[SentimentReview] = []
    longest_text = 0
    for row in scope.db.execute(statement).all():
        review = SentimentReview(*row)
        longest_text = max(longest_text, len(review.text or ""))
        # Длинный отзыв не должен увеличивать объём инференса всей пачки.
        if batch and longest_text * (len(batch) + 1) > SENTIMENT_PADDED_TEXT_BUDGET:
            break
        batch.append(review)
    return batch


def _result_rows(response: SentimentResponse) -> list[ResultRow]:
    analyzed_at = datetime.now(UTC)
    return [
        {
            "review_id": UUID(result.id),
            "status": "done" if result.status == "ok" else "skipped",
            "reason": result.reason,
            "method": result.method,
            "label": result.label,
            "p_pos": result.probs.pos if result.probs else None,
            "p_neu": result.probs.neu if result.probs else None,
            "p_neg": result.probs.neg if result.probs else None,
            "score": result.score,
            "model_version": response.model_version,
            "analyzed_at": analyzed_at,
        }
        for result in response.results
    ]


def _save_results(scope: OrgScope, rows: list[ResultRow]) -> None:
    # Одинаковый порядок записи при параллельных запусках, даже если ML переставил ответы.
    rows.sort(key=lambda row: str(row["review_id"]))
    statement = insert(ReviewSentiment).values(rows)
    changes = {key: statement.excluded[key] for key in rows[0] if key != "review_id"}
    scope.db.execute(
        statement.on_conflict_do_update(
            index_elements=[ReviewSentiment.review_id],
            set_=changes | {"updated_at": func.now()},
            where=ReviewSentiment.status == "error",
        )
    )
