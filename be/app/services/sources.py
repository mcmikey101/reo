import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from httpx import Client
from sqlalchemy import Select, func, select, text, true, update
from sqlalchemy.dialects.postgresql import insert

from app.clients import yandex_maps
from app.clients.ml import SENTIMENT_TIMEOUT
from app.config import get_settings
from app.db import get_sessionmaker
from app.errors import AppError, NotFoundError
from app.models import Point, Review, ReviewSentiment, Source
from app.schemas.sources import (
    SourceAnalysis,
    SourceCreate,
    SourceList,
    SourceListParams,
    SourceOut,
)
from app.scope import OrgScope
from app.services.sentiment import (
    ANALYSIS_RUN_LEASE,
    AnalysisBusyError,
    AnalysisRunExpired,
    ImportSentimentSummary,
    analyze_source,
)

logger = logging.getLogger(__name__)
RUN_LEASE = timedelta(minutes=15)
INTERRUPTED = "Сбор прервался. Запустите его снова"


class SourceExistsError(AppError):
    status_code = 409
    code = "source_exists"
    message = "Эта площадка уже подключена к точке"


class CollectionBusyError(AppError):
    status_code = 503
    code = "collection_busy"
    message = "Все обработчики сбора заняты. Повторите запрос позже"


class CollectionNotSupportedError(AppError):
    status_code = 409
    code = "collection_not_supported"
    message = "Для этого источника сбор недоступен"


class AnalysisNotSupportedError(AppError):
    status_code = 409
    code = "analysis_not_supported"
    message = "Для этого источника запуск анализа недоступен"


class SourceUrlConflictError(AppError):
    status_code = 409
    code = "source_url_conflict"
    message = "Ссылку можно изменить после ошибки сбора, пока у источника нет собранных отзывов"


class CollectionRunExpired(Exception):
    """Источник удалён или попытка сбора потеряла право на запись."""


def select_sources(scope: OrgScope) -> Select[tuple[Source]]:
    return (
        scope.select(Point)
        .with_only_columns(Source, maintain_column_froms=True)
        .join(Source, Source.point_id == Point.id)
    )


def list_sources(scope: OrgScope, params: SourceListParams) -> SourceList:
    statement = select_sources(scope)
    if params.point_id is not None:
        scope.get(Point, params.point_id, message="Точка не найдена")
        statement = statement.where(Source.point_id == params.point_id)
    if params.status is not None:
        statement = statement.where(Source.effective_status() == params.status)

    total = scope.db.scalar(statement.with_only_columns(func.count())) or 0
    page = (
        _with_review_stats(statement)
        .order_by(Source.created_at.desc(), Source.id)
        .offset(params.offset)
        .limit(params.limit)
    )
    return SourceList(
        items=[_output(*row) for row in scope.db.execute(page)],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


def get_source(scope: OrgScope, source_id: UUID) -> SourceOut:
    row = scope.db.execute(
        _with_review_stats(select_sources(scope).where(Source.id == source_id))
    ).one_or_none()
    if row is None:
        raise NotFoundError("Источник не найден")
    return _output(*row)


def create_source(
    scope: OrgScope, data: SourceCreate, *, allow_start: bool
) -> tuple[SourceOut, UUID]:
    point_id = scope.db.scalar(
        scope.select(Point)
        .with_only_columns(Point.id)
        .where(Point.id == data.point_id)
        .with_for_update(read=True, key_share=True, of=Point)
    )
    if point_id is None:
        raise NotFoundError("Точка не найдена")

    same_platform = select_sources(scope).where(
        Source.point_id == point_id, Source.kind == "parser", Source.platform == data.platform
    )
    if not allow_start:
        existing_id = scope.db.scalar(same_platform.with_only_columns(Source.id))
        if existing_id is not None:
            raise SourceExistsError(details={"source_id": str(existing_id)})
        raise CollectionBusyError()

    run_id = uuid4()
    source = scope.db.scalar(
        insert(Source)
        .values(
            point_id=point_id,
            kind="parser",
            name="Яндекс Карты",
            platform=data.platform,
            url=data.url,
            status="collecting",
            collection_run_id=run_id,
            collection_lease_until=func.clock_timestamp() + RUN_LEASE,
        )
        .on_conflict_do_nothing(
            index_elements=[Source.point_id, Source.platform],
            index_where=text("kind = 'parser'"),
        )
        .returning(Source)
    )
    if source is None:
        existing_id = scope.db.scalars(same_platform.with_only_columns(Source.id)).one()
        raise SourceExistsError(details={"source_id": str(existing_id)})
    return _commit_source(scope, source.id), run_id


def start_collection(
    scope: OrgScope, source_id: UUID, *, allow_start: bool
) -> tuple[SourceOut, UUID | None]:
    source = _lock_collection_source(scope, source_id)
    now = scope.db.scalar(select(func.clock_timestamp()))
    if source.collection_lease_until is not None and source.collection_lease_until > now:
        return get_source(scope, source.id), None
    if not allow_start:
        raise CollectionBusyError()

    return _begin_collection(scope, source, now)


def replace_source_url(
    scope: OrgScope, source_id: UUID, url: str, *, allow_start: bool
) -> tuple[SourceOut, UUID]:
    source = _lock_collection_source(scope, source_id)
    current = get_source(scope, source.id)
    if current.status != "error" or source.last_collected_at is not None or current.reviews_count:
        raise SourceUrlConflictError()
    if not allow_start:
        raise CollectionBusyError()

    source.url = url
    now = scope.db.scalar(select(func.clock_timestamp()))
    return _begin_collection(scope, source, now)


def start_source_analysis(
    scope: OrgScope, source_id: UUID, *, allow_start: bool = True
) -> tuple[SourceOut, UUID | None]:
    source = _lock_source(scope, source_id)
    if source.kind != "parser" or source.status == "paused":
        raise AnalysisNotSupportedError()
    current = get_source(scope, source_id)
    if current.analysis.status in ("running", "done") or not current.reviews_count:
        return current, None
    if not allow_start:
        raise AnalysisBusyError()

    now = scope.db.scalar(select(func.clock_timestamp()))
    run_id = _begin_analysis(source, now)
    return _commit_source(scope, source.id), run_id


def _lock_source(scope: OrgScope, source_id: UUID) -> Source:
    source = scope.db.scalar(
        select_sources(scope).where(Source.id == source_id).with_for_update(of=Source)
    )
    if source is None:
        raise NotFoundError("Источник не найден")
    return source


def _lock_collection_source(scope: OrgScope, source_id: UUID) -> Source:
    source = _lock_source(scope, source_id)
    if source.kind != "parser" or source.platform != "yandex_maps" or source.status == "paused":
        raise CollectionNotSupportedError()
    return source


def _begin_collection(scope: OrgScope, source: Source, now: datetime) -> tuple[SourceOut, UUID]:
    run_id = uuid4()
    source.status = "collecting"
    source.last_error = None
    source.collection_run_id = run_id
    source.collection_lease_until = now + RUN_LEASE
    return _commit_source(scope, source.id), run_id


def _begin_analysis(source: Source, now: datetime) -> UUID:
    run_id = uuid4()
    source.analysis_run_id = run_id
    source.analysis_lease_until = now + ANALYSIS_RUN_LEASE
    source.analysis_failed = False
    return run_id


def _commit_source(scope: OrgScope, source_id: UUID) -> SourceOut:
    scope.db.flush()
    result = get_source(scope, source_id)
    scope.db.commit()
    return result


def run_collection(organization_id: UUID, source_id: UUID, run_id: UUID) -> bool:
    """Сохранить отзывы и сообщить, нужен ли отдельный запуск анализа."""
    with get_sessionmaker()() as db:
        scope = OrgScope(db, organization_id)
        owned_source = select_sources(scope).where(
            Source.id == source_id,
            Source.collection_run_id == run_id,
            Source.collection_lease_until > func.clock_timestamp(),
        )

        def renew() -> str:
            with db.begin():
                url = db.scalar(
                    update(Source)
                    .where(Source.id.in_(owned_source.with_only_columns(Source.id)))
                    .where(
                        Source.collection_run_id == run_id,
                        Source.collection_lease_until > func.clock_timestamp(),
                    )
                    .values(collection_lease_until=func.clock_timestamp() + RUN_LEASE)
                    .returning(Source.url)
                )
                if url is None:
                    raise CollectionRunExpired
                return url

        try:
            card_url, reviews = yandex_maps.download_reviews(renew(), before_page=renew)
            with db.begin():
                source = db.scalar(owned_source.with_for_update(of=Source))
                if source is None:
                    return False
                now = db.scalar(select(func.clock_timestamp()))
                if _save_reviews(scope, source.id, reviews):
                    source.last_collected_at = now
                source.url = card_url
                _finish_collection(source)
                if source.analysis_lease_until is None or source.analysis_lease_until <= now:
                    _, pending, errors = db.execute(_review_counts(source.id)).one()
                    return bool(pending or errors)
            return False
        except CollectionRunExpired:
            return False
        except yandex_maps.CollectionError as exc:
            error = str(exc)
        except Exception:
            logger.exception("Источник %s: не удалось завершить сбор", source_id)
            error = "Не удалось сохранить результат сбора. Повторите позже"

        with db.begin():
            source = db.scalar(owned_source.with_for_update(of=Source))
            if source is not None:
                _finish_collection(source, error=error)
        return False


def run_collected_analysis(organization_id: UUID, source_id: UUID) -> None:
    with get_sessionmaker()() as db:
        scope = OrgScope(db, organization_id)
        try:
            _, run_id = start_source_analysis(scope, source_id)
        except (NotFoundError, AnalysisNotSupportedError):
            return
    if run_id is not None:
        run_source_analysis(organization_id, source_id, run_id)


def run_source_analysis(
    organization_id: UUID, source_id: UUID, run_id: UUID
) -> ImportSentimentSummary | None:
    with get_sessionmaker()() as db:
        scope = OrgScope(db, organization_id)
        owned_source = select_sources(scope).where(
            Source.id == source_id,
            Source.analysis_run_id == run_id,
            Source.analysis_lease_until > func.clock_timestamp(),
        )

        def renew_run() -> None:
            renewed = db.scalar(
                update(Source)
                .where(Source.id.in_(owned_source.with_only_columns(Source.id)))
                .where(
                    Source.analysis_run_id == run_id,
                    Source.analysis_lease_until > func.clock_timestamp(),
                )
                .values(analysis_lease_until=func.clock_timestamp() + ANALYSIS_RUN_LEASE)
                .returning(Source.id)
            )
            if renewed is None:
                raise AnalysisRunExpired

        retry_errors = True
        while True:
            try:
                with Client(
                    base_url=get_settings().ml_url, timeout=SENTIMENT_TIMEOUT, trust_env=False
                ) as client:
                    summary = analyze_source(
                        scope, source_id, client, renew_run=renew_run, retry_errors=retry_errors
                    )
            except (NotFoundError, AnalysisRunExpired):
                return None
            except Exception:
                logger.exception("Источник %s: не удалось завершить анализ", source_id)
                summary = None

            with db.begin():
                source = db.scalar(owned_source.with_for_update(of=Source))
                if source is None:
                    return None
                _, pending, _ = db.execute(_review_counts(source.id)).one()
                # Сбор мог добавить отзывы до курсора текущего прохода. Проверяем под
                # той же блокировкой, которую сбор берёт при сохранении отзывов.
                if summary is not None and pending:
                    retry_errors = False
                    continue
                source.analysis_run_id = None
                source.analysis_lease_until = None
                source.analysis_failed = summary is None
            return summary


def _save_reviews(scope: OrgScope, source_id: UUID, reviews: list[yandex_maps.Review]) -> bool:
    if not reviews:
        return False
    statement = (
        insert(Review)
        .values(
            [
                {
                    "source_id": source_id,
                    "date": review.date,
                    "text": review.text,
                    "rating": review.rating,
                    "external_id": review.external_id,
                    "url": review.url,
                    "dedup_key": review.dedup_key,
                }
                for review in reviews
            ]
        )
        .on_conflict_do_nothing(index_elements=[Review.source_id, Review.dedup_key])
        .returning(Review.id)
    )
    return scope.db.scalar(statement) is not None


def _finish_collection(source: Source, *, error: str | None = None) -> None:
    source.status = "error" if error else "ok"
    source.last_error = error
    source.collection_run_id = None
    source.collection_lease_until = None


def _review_counts(source_id):
    return (
        select(
            func.count().label("total"),
            func.count().filter(ReviewSentiment.review_id.is_(None)).label("pending"),
            func.count().filter(ReviewSentiment.status == "error").label("errors"),
        )
        .select_from(Review)
        .outerjoin(ReviewSentiment, ReviewSentiment.review_id == Review.id)
        .where(Review.source_id == source_id)
    )


def _with_review_stats(statement: Select):
    counts = _review_counts(Source.id).correlate(Source).lateral()
    return statement.join(counts, true()).add_columns(
        counts.c.total,
        counts.c.pending,
        counts.c.errors,
        Source.collection_expired(),
        func.statement_timestamp(),
    )


def _output(
    source: Source, count: int, pending: int, errors: int, expired: bool, now: datetime
) -> SourceOut:
    return SourceOut(
        id=source.id,
        point_id=source.point_id,
        kind=source.kind,
        name=source.name,
        platform=source.platform,
        url=source.url,
        status="error" if expired else source.status,
        reviews_count=count,
        last_collected_at=source.last_collected_at.astimezone(UTC)
        if source.last_collected_at
        else None,
        last_error=INTERRUPTED if expired else source.last_error,
        analysis=_analysis_status(source, count, pending, errors, now)
        if source.kind == "parser"
        else None,
    )


def _analysis_status(
    source: Source, count: int, pending: int, errors: int, now: datetime
) -> SourceAnalysis:
    if source.analysis_lease_until is not None:
        if source.analysis_lease_until > now:
            return SourceAnalysis(status="running")
        return SourceAnalysis(status="error", error="Анализ прервался. Запустите его снова")
    if source.analysis_failed:
        return SourceAnalysis(status="error", error="Не удалось завершить анализ")
    if errors:
        return SourceAnalysis(status="error", error="Не удалось обработать часть или все отзывы")
    return SourceAnalysis(status="pending" if pending or not count else "done")
