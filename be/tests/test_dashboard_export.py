import json
from datetime import UTC, date, datetime
from io import BytesIO
from uuid import uuid4

import httpx
import pytest
from openpyxl import load_workbook

from app.models import Point, Review, ReviewSentiment, Source
from app.seed import DEMO_ORG_ID, OTHER_ORG_ID, POINTS

URL = "/dashboard/export.xlsx"
PERIOD = {"date_from": "2026-11-24", "date_to": "2026-12-13"}
POINT, OTHER_POINT, *_ = [
    point["id"] for point in POINTS if point["organization_id"] == DEMO_ORG_ID
]
FOREIGN_POINT = next(point["id"] for point in POINTS if point["organization_id"] == OTHER_ORG_ID)


def _add_review(db, source, day, *, status="done", label="negative", score=-1.0, rating=1):
    review_id = uuid4()
    db.add(
        Review(
            id=review_id,
            source_id=source.id,
            date=date.fromisoformat(day),
            text="Долго ждали заказ",
            rating=rating,
            dedup_key=str(review_id),
        )
    )
    if status is not None:
        db.flush()
        db.add(
            ReviewSentiment(
                review_id=review_id,
                status=status,
                label=label,
                score=score,
                analyzed_at=datetime(2026, 12, 14, 12, tzinfo=UTC) if status != "error" else None,
            )
        )
    return str(review_id)


@pytest.fixture
def selection(review_db):
    db = review_db
    db.get(Point, POINT).name = "=1+1"
    selected = Source(point_id=POINT, kind="csv", name="Выбранный")
    wrong_source = Source(point_id=POINT, kind="parser", name="Другой источник")
    wrong_point = Source(point_id=OTHER_POINT, kind="csv", name="Другая точка")
    foreign = Source(point_id=FOREIGN_POINT, kind="csv", name="Чужая организация")
    db.add_all([selected, wrong_source, wrong_point, foreign])
    db.flush()
    for source in (wrong_source, wrong_point, foreign):
        _add_review(db, source, "2026-11-30")
    _add_review(db, selected, "2026-11-23")
    _add_review(db, selected, "2026-12-14")
    first = _add_review(db, selected, PERIOD["date_from"])
    last = _add_review(db, selected, PERIOD["date_to"])
    _add_review(db, selected, "2026-12-01", label="positive", score=0.5, rating=5)
    _add_review(db, selected, "2026-12-02", status=None, rating=None)
    _add_review(db, selected, "2026-12-03", status="skipped", label=None, score=None, rating=None)
    _add_review(db, selected, "2026-12-04", status="error", label=None, score=None, rating=None)
    params = PERIOD | {
        "point_ids": [str(POINT), str(FOREIGN_POINT)],
        "source_ids": [str(selected.id), str(wrong_point.id), str(foreign.id)],
    }
    db.commit()
    return params, {first, last}


def _get_workbook(api, params):
    response = api.get(URL, params=params)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.headers["cache-control"] == "no-store"
    filename = f"reo-analysis-{params['date_from']}_{params['date_to']}.xlsx"
    assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
    return load_workbook(BytesIO(response.content), read_only=True)


def test_export_matches_dashboard_selection_and_includes_groups(review_api, selection, monkeypatch):
    params, review_ids = selection
    dashboard_response = review_api.get("/dashboard", params=params)
    assert dashboard_response.status_code == 200
    dashboard = dashboard_response.json()

    def ml_response(self, request):
        assert request.url.path == "/v1/problems"
        assert {review["id"] for review in json.loads(request.content)["reviews"]} == review_ids
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "reason": None,
                "model_version": "problems-1",
                "embedding_version": "test-1",
                "ungrouped_review_ids": [],
                "groups": [{"name": "Долго ждали заказ", "review_ids": sorted(review_ids)}],
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", ml_response)
    workbook = _get_workbook(review_api, params)
    filters = dict(workbook["Выборка"].values)
    kpis = dict(workbook["Показатели"].values)
    assert filters["Организация"] == "Кофейня «Зерно»"
    assert filters["Дата начала"] == PERIOD["date_from"]
    assert filters["Дата окончания"] == PERIOD["date_to"]
    assert filters["Последний анализ тональности"] == "2026-12-14T15:00:00+03:00"
    assert filters["Анализ тональности"].startswith("Устарел")
    assert filters["Без результата или с ошибкой"] == 2
    for title, key in (
        ("Отзывы", "reviews_count"),
        ("Обработанные отзывы", "processed_reviews_count"),
        ("Индекс удовлетворённости", "satisfaction_index"),
        ("Средний рейтинг", "average_rating"),
        ("Отзывы с оценкой", "ratings_count"),
        ("Доля позитива, %", "positive_share_pct"),
        ("Доля негатива, %", "negative_share_pct"),
    ):
        assert kpis[title] == pytest.approx(dashboard["kpis"][key])
    assert kpis["Отзывы"] == 6
    assert kpis["Без тональности"] == 3
    _, *weeks = workbook["Динамика по неделям"].values
    assert [row[:1] + row[2:4] for row in weeks] == [
        (week["week_start"], week["processed_reviews_count"], week["score_sum"])
        for week in dashboard["weekly"]
    ]
    assert [row[6:9] for row in weeks] == [(0, 1, 0), (0, 0, 3), (0, 1, 0)]
    _, point = workbook["Точки"].values
    assert point[0] == "=1+1"
    assert workbook["Точки"]["A2"].data_type == "s"
    assert point[2:5] == (str(POINT), 6, 25)
    _, group = workbook["Проблемы клиентов"].values
    assert group[:2] == ("Долго ждали заказ", 2)
    assert group[2] == pytest.approx(100 * 2 / 6)
    workbook.close()


def test_export_survives_unavailable_groups(review_api, selection):
    params, _ = selection
    workbook = _get_workbook(review_api, params)
    assert "Проблемы клиентов" not in workbook.sheetnames
    assert "временно недоступен" in dict(workbook["Выборка"].values)["Группы жалоб"]
    assert dict(workbook["Показатели"].values)["Отзывы"] == 6
    workbook.close()


def test_empty_export_preserves_blank_kpis(review_api):
    workbook = _get_workbook(review_api, PERIOD)
    filters = dict(workbook["Выборка"].iter_rows(max_col=2, values_only=True))
    assert filters["Анализ тональности"] == "В выборке нет отзывов"
    kpis = dict(workbook["Показатели"].iter_rows(max_col=2, values_only=True))
    assert kpis["Отзывы"] == 0
    assert kpis["Индекс удовлетворённости"] is None
    assert len(list(workbook["Точки"].values)) == 1
    assert "Проблемы клиентов" not in workbook.sheetnames
    workbook.close()


def test_export_requires_session(client):
    assert client.get(URL).status_code == 401


def test_export_rejects_invalid_dates(review_api):
    response = review_api.get(URL, params={"date_from": "2026-12-14", "date_to": "2026-12-13"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
