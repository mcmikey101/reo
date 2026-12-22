from collections.abc import Iterable, Iterator
from datetime import date, datetime
from io import BytesIO
from uuid import UUID

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import Row, func, or_, tuple_

from app.clients.ml import (
    InvalidProblemsResponseError,
    ProblemsTimeoutError,
    ProblemsUnavailableError,
)
from app.models import Organization, Point, ReviewSentiment
from app.schemas.review_selection import MOSCOW, ReviewSelection
from app.scope import OrgScope
from app.services.dashboard import (
    WEEK_START,
    dashboard_metric_columns,
    monday_ordinal,
    summarize_dashboard_metrics,
)
from app.services.problems import build_problems
from app.services.review_selection import select_reviews
from app.services.sentiment import satisfaction_index

CellValue = str | int | float | None


def export_dashboard(scope: OrgScope, selection: ReviewSelection) -> bytes:
    organization = scope.db.get(Organization, scope.organization_id)
    organization_name = (
        organization.name if organization is not None else str(scope.organization_id)
    )
    finished = ReviewSentiment.status.in_(("done", "skipped"))
    # Итоги дашборда и таблица точек считаются из одного снимка отзывов.
    statement = (
        select_reviews(scope, selection)
        .with_only_columns(
            WEEK_START,
            Point.id.label("point_id"),
            Point.name,
            Point.address,
            *dashboard_metric_columns(),
            func.max(ReviewSentiment.analyzed_at).filter(finished).label("analyzed_at"),
            func.count()
            .filter(or_(ReviewSentiment.status.is_(None), ReviewSentiment.status == "error"))
            .label("unfinished_count"),
            maintain_column_froms=True,
        )
        .group_by(func.grouping_sets(WEEK_START, tuple_(Point.id, Point.name, Point.address)))
        .order_by(WEEK_START, Point.name, Point.id)
    )
    rows = scope.db.execute(statement).all()
    weeks = {row.week_start: row for row in rows if row.week_start is not None}
    points = [row for row in rows if row.point_id is not None]
    kpis, sentiment = summarize_dashboard_metrics(list(weeks.values()))
    analyzed_at = max((row.analyzed_at for row in weeks.values() if row.analyzed_at), default=None)
    unfinished_count = sum(row.unfinished_count for row in weeks.values())

    problems = None
    try:
        problems = build_problems(scope, selection)
    except (ProblemsUnavailableError, ProblemsTimeoutError, InvalidProblemsResponseError) as exc:
        problems_status = exc.message
    else:
        if problems.total != kpis.reviews_count:
            problems_status = "Выборка изменилась во время выгрузки. Повторите скачивание."
            problems = None
        else:
            problems_status = problems.message or "Группы рассчитаны"

    workbook = Workbook(write_only=True)
    _write_sheet(
        workbook,
        "Выборка",
        ("Параметр", "Значение"),
        (34, 88),
        [
            ("Организация", organization_name),
            ("Дата начала", selection.date_from.isoformat()),
            ("Дата окончания", selection.date_to.isoformat()),
            ("Часовой пояс", MOSCOW.key),
            ("Время выгрузки", datetime.now(MOSCOW).isoformat(timespec="seconds")),
            ("Последний анализ тональности", _moscow_timestamp(analyzed_at)),
            (
                "Анализ тональности",
                _analysis_status(
                    kpis.reviews_count, kpis.processed_reviews_count, unfinished_count
                ),
            ),
            ("Без результата или с ошибкой", unfinished_count),
            ("Группы жалоб", problems_status),
            *_filter_rows("Точки", selection.point_ids, "Все точки организации"),
            *_filter_rows("Источники", selection.source_ids, "Все источники выбранных точек"),
        ],
    )
    _write_sheet(
        workbook,
        "Показатели",
        ("Показатель", "Значение"),
        (32, 16),
        [
            ("Отзывы", kpis.reviews_count),
            ("Обработанные отзывы", kpis.processed_reviews_count),
            ("Индекс удовлетворённости", kpis.satisfaction_index),
            ("Средний рейтинг", kpis.average_rating),
            ("Отзывы с оценкой", kpis.ratings_count),
            ("Доля позитива, %", kpis.positive_share_pct),
            ("Доля негатива, %", kpis.negative_share_pct),
            ("Позитивные", sentiment.positive),
            ("Нейтральные", sentiment.neutral),
            ("Негативные", sentiment.negative),
            (
                "Без тональности",
                _unlabeled_count(
                    kpis.reviews_count, sentiment.positive, sentiment.neutral, sentiment.negative
                ),
            ),
        ],
    )
    _write_sheet(
        workbook,
        "Динамика по неделям",
        (
            "Начало недели",
            "Отзывы",
            "Обработано",
            "Сумма score",
            "Индекс",
            "Позитивные",
            "Нейтральные",
            "Негативные",
            "Без тональности",
        ),
        (18, 12, 16, 16, 12, 15, 15, 15, 21),
        _weekly_rows(selection, weeks),
    )
    _write_sheet(
        workbook,
        "Точки",
        ("Точка", "Адрес", "UUID точки", "Отзывы", "Индекс", "Позитив, %", "Негатив, %", "Рейтинг"),
        (28, 42, 38, 12, 12, 15, 15, 12),
        _point_rows(points),
    )
    if problems is not None and problems.groups:
        _write_sheet(
            workbook,
            "Проблемы клиентов",
            ("Группа жалоб", "Отзывы", "Доля от выборки, %"),
            (60, 12, 24),
            ((group.name, group.review_count, group.share_pct) for group in problems.groups),
        )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _moscow_timestamp(value: datetime | None) -> str | None:
    return value.astimezone(MOSCOW).isoformat(timespec="seconds") if value is not None else None


def _filter_rows(label: str, ids: list[UUID], default: str) -> list[tuple[str, str]]:
    if not ids:
        return [(label, default)]
    return [(label, str(record_id)) for record_id in dict.fromkeys(ids)]


def _analysis_status(reviews_count: int, processed_count: int, unfinished_count: int) -> str:
    if not reviews_count:
        return "В выборке нет отзывов"
    if not processed_count:
        return "Тональность не определена"
    if unfinished_count:
        return "Устарел: часть отзывов ещё не обработана или обработана с ошибкой"
    return "Актуален"


def _unlabeled_count(total: int, positive: int, neutral: int, negative: int) -> int:
    return total - positive - neutral - negative


def _weekly_rows(
    selection: ReviewSelection, weeks: dict[date, Row]
) -> Iterator[tuple[CellValue, ...]]:
    for ordinal in range(monday_ordinal(selection.date_from), selection.date_to.toordinal() + 1, 7):
        monday = date.fromordinal(ordinal)
        row = weeks.get(monday)
        if row is None:
            yield (monday.isoformat(), 0, 0, 0.0, None, 0, 0, 0, 0)
            continue
        processed = row.processed_reviews_count
        yield (
            monday.isoformat(),
            row.reviews_count,
            processed,
            row.score_sum,
            satisfaction_index(row.score_sum / processed) if processed else None,
            row.positive,
            row.neutral,
            row.negative,
            _unlabeled_count(row.reviews_count, row.positive, row.neutral, row.negative),
        )


def _point_rows(points: list[Row]) -> Iterator[tuple[CellValue, ...]]:
    for point in points:
        kpis, _ = summarize_dashboard_metrics([point])
        yield (
            point.name,
            point.address,
            str(point.point_id),
            kpis.reviews_count,
            kpis.satisfaction_index,
            kpis.positive_share_pct,
            kpis.negative_share_pct,
            kpis.average_rating,
        )


def _write_sheet(
    workbook: Workbook,
    title: str,
    headers: tuple[str, ...],
    widths: tuple[int, ...],
    rows: Iterable[tuple[CellValue, ...]],
) -> None:
    sheet = workbook.create_sheet(title)
    sheet.freeze_panes = "A2"
    for column, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(column)].width = width

    header_cells = []
    for label in headers:
        cell = WriteOnlyCell(sheet, value=label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="27445C")
        header_cells.append(cell)
    sheet.append(header_cells)

    for row in rows:
        cells = []
        for value in row:
            if isinstance(value, str):
                cleaned = (
                    ILLEGAL_CHARACTERS_RE.sub("", value).replace("\ufffe", "").replace("\uffff", "")
                )
                cell = WriteOnlyCell(sheet, value=cleaned)
                # Названия и адреса сохраняются текстом, включая строки с начальным '='.
                cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True)
                cells.append(cell)
            else:
                cells.append(value)
        sheet.append(cells)
