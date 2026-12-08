import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Select, func, select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.clients import yandex_maps
from app.db import get_sessionmaker
from app.errors import AppError, NotFoundError
from app.models import Point, Review, Source
from app.schemas.sources import SourceCreate, SourceList, SourceListParams, SourceOut
from app.scope import OrgScope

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
        statement.add_columns(_review_count(), Source.collection_expired())
        .order_by(Source.created_at.desc(), Source.id)
        .offset(params.offset)
        .limit(params.limit)
    )
    return SourceList(
        items=[
            _output(source, count, expired=expired)
            for source, count, expired in scope.db.execute(page)
        ],
        total=total,
        limit=params.limit,
        offset=params.offset,
    )


def get_source(scope: OrgScope, source_id: UUID) -> SourceOut:
    row = scope.db.execute(
        select_sources(scope)
        .where(Source.id == source_id)
        .add_columns(_review_count(), Source.collection_expired())
    ).one_or_none()
    if row is None:
        raise NotFoundError("Источник не найден")
    source, count, expired = row
    return _output(source, count, expired=expired)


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
    result = _output(source, 0)
    scope.db.commit()
    return result, run_id


def start_collection(
    scope: OrgScope, source_id: UUID, *, allow_start: bool
) -> tuple[SourceOut, UUID | None]:
    source = _lock_collection_source(scope, source_id)
    now = scope.db.scalar(select(func.clock_timestamp()))
    count = scope.db.scalar(select(func.count()).where(Review.source_id == source.id))
    if source.collection_lease_until is not None and source.collection_lease_until > now:
        return _output(source, count), None
    if not allow_start:
        raise CollectionBusyError()

    return _begin_collection(scope, source, count, now)


def replace_source_url(
    scope: OrgScope, source_id: UUID, url: str, *, allow_start: bool
) -> tuple[SourceOut, UUID]:
    source = _lock_collection_source(scope, source_id)
    status, count = scope.db.execute(
        select(Source.effective_status(), _review_count()).where(Source.id == source.id)
    ).one()
    if status != "error" or source.last_collected_at is not None or count:
        raise SourceUrlConflictError()
    if not allow_start:
        raise CollectionBusyError()

    source.url = url
    now = scope.db.scalar(select(func.clock_timestamp()))
    return _begin_collection(scope, source, count, now)


def _lock_collection_source(scope: OrgScope, source_id: UUID) -> Source:
    source = scope.db.scalar(
        select_sources(scope).where(Source.id == source_id).with_for_update(of=Source)
    )
    if source is None:
        raise NotFoundError("Источник не найден")
    if source.kind != "parser" or source.platform != "yandex_maps" or source.status == "paused":
        raise CollectionNotSupportedError()
    return source


def _begin_collection(
    scope: OrgScope, source: Source, count: int, now: datetime
) -> tuple[SourceOut, UUID]:
    run_id = uuid4()
    source.status = "collecting"
    source.last_error = None
    source.collection_run_id = run_id
    source.collection_lease_until = now + RUN_LEASE
    result = _output(source, count)
    scope.db.commit()
    return result, run_id


def run_collection(organization_id: UUID, source_id: UUID, run_id: UUID) -> None:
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
                    return
                if _save_reviews(scope, source.id, reviews):
                    source.last_collected_at = db.scalar(select(func.clock_timestamp()))
                source.url = card_url
                _finish(source)
            return
        except CollectionRunExpired:
            return
        except yandex_maps.CollectionError as exc:
            error = str(exc)
        except Exception:
            logger.exception("Источник %s: не удалось завершить сбор", source_id)
            error = "Не удалось сохранить результат сбора. Повторите позже"

        with db.begin():
            source = db.scalar(owned_source.with_for_update(of=Source))
            if source is not None:
                _finish(source, error=error)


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


def _finish(source: Source, *, error: str | None = None) -> None:
    source.status = "error" if error else "ok"
    source.last_error = error
    source.collection_run_id = None
    source.collection_lease_until = None


def _review_count():
    return (
        select(func.count())
        .where(Review.source_id == Source.id)
        .correlate(Source)
        .scalar_subquery()
    )


def _output(source: Source, count: int, *, expired: bool = False) -> SourceOut:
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
    )
