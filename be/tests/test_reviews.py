from datetime import date
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_scope
from app.main import create_app
from app.models import Review, ReviewSentiment, Source
from app.seed import DEMO_ORG_ID, OTHER_ORG_ID, POINTS

CSV_POINT, PARSER_POINT, *_ = [p["id"] for p in POINTS if p["organization_id"] == DEMO_ORG_ID]
FOREIGN_POINT = next(p["id"] for p in POINTS if p["organization_id"] == OTHER_ORG_ID)
PERIOD = {"date_from": "2026-11-24", "date_to": "2026-12-13"}
CHART = {"chart_date_from": "2026-11-23", "chart_date_to": "2026-11-29"}


def _parser_source(db: Session, point_id: UUID, *, include_skipped: bool = False) -> UUID:
    source = Source(
        point_id=point_id,
        kind="parser",
        name="Отзывы с площадки",
        platform="Площадка",
        url="https://example.com/places/1",
    )
    db.add(source)
    db.flush()
    review = Review(
        source_id=source.id,
        date=date(2026, 11, 29),
        text=None,
        rating=4,
        dedup_key="external-1",
        external_id="1",
        url="https://example.com/reviews/1",
    )
    db.add(review)
    db.flush()
    db.add(ReviewSentiment(review_id=review.id, status="done", label="positive", score=1.0))
    if include_skipped:
        skipped = Review(source_id=source.id, date=date(2026, 11, 27), dedup_key="external-2")
        db.add(skipped)
        db.flush()
        db.add(ReviewSentiment(review_id=skipped.id, status="skipped", reason="no_text_no_rating"))
    return source.id


@pytest.fixture
def sources(review_api: TestClient, review_db: Session) -> tuple[UUID, UUID, UUID]:
    csv = (
        "date,text,rating\n"
        "2026-11-23,До начала,5\n"
        "2026-11-24,Хороший кофе,5\n"
        "2026-11-24,Обычный кофе,3\n"
        "2026-11-29,Хороший сервис,5\n"
        "2026-11-29,Ожидает,\n"
        "2026-11-30,Долго ждали,2\n"
        "2026-12-01,Ошибка,\n"
    )
    response = review_api.post(
        "/imports/csv",
        data={"point_id": str(CSV_POINT)},
        files={"file": ("reviews.csv", csv.encode(), "text/csv")},
    )
    assert response.status_code == 201, response.text
    csv_source = UUID(response.json()["source_id"])
    results = {
        "До начала": ("done", "positive", 1.0),
        "Хороший кофе": ("done", "positive", 1.0),
        "Обычный кофе": ("done", "neutral", 0.0),
        "Хороший сервис": ("done", "positive", 1.0),
        "Долго ждали": ("done", "negative", -1.0),
        "Ошибка": ("error", None, None),
    }
    for review in review_db.scalars(select(Review).where(Review.source_id == csv_source)):
        if review.text in results:
            status, label, score = results[review.text]
            review_db.add(
                ReviewSentiment(review_id=review.id, status=status, label=label, score=score)
            )
    parser_source = _parser_source(review_db, PARSER_POINT, include_skipped=True)
    foreign_source = _parser_source(review_db, FOREIGN_POINT)
    review_db.commit()
    return csv_source, parser_source, foreign_source


def _reviews(api: TestClient, **params):
    response = api.get("/reviews", params=PERIOD | params)
    assert response.status_code == 200, response.text
    return response.json()


def test_reviews_use_dashboard_selection_and_return_source_details(review_api, sources):
    csv_id, parser_id, foreign_id = sources
    params = PERIOD | {
        "point_ids": [CSV_POINT, PARSER_POINT, FOREIGN_POINT],
        "source_ids": [csv_id, parser_id, foreign_id],
    }
    dashboard = review_api.get("/dashboard", params=params)
    assert dashboard.status_code == 200, dashboard.text
    page = _reviews(review_api, **params)
    assert page["total"] == dashboard.json()["kpis"]["reviews_count"] == 8
    assert {item["point"]["id"] for item in page["items"]} == {str(CSV_POINT), str(PARSER_POINT)}

    original = next(item for item in page["items"] if item["external_id"] == "1")
    assert str(UUID(original["id"])) == original["id"]
    assert {key: value for key, value in original.items() if key != "id"} == {
        "date": "2026-11-29",
        "text": None,
        "rating": 4,
        "point": {
            "id": str(PARSER_POINT),
            "name": "Зерно на Арбате",
            "address": "Москва, ул. Арбат, 24",
        },
        "source": {
            "id": str(parser_id),
            "name": "Отзывы с площадки",
            "kind": "parser",
            "platform": "Площадка",
            "url": "https://example.com/places/1",
        },
        "sentiment": "positive",
        "analysis_status": "done",
        "external_id": "1",
        "url": "https://example.com/reviews/1",
    }
    pending = next(item for item in page["items"] if item["text"] == "Ожидает")
    assert pending["analysis_status"] == "pending"
    assert pending["sentiment"] is pending["url"] is pending["rating"] is None
    assert {item["analysis_status"] for item in page["items"] if item["sentiment"] is None} == {
        "pending",
        "skipped",
        "error",
    }


def test_reviews_chart_interval_intersects_selection_and_combines_filters(review_api, sources):
    csv_id, parser_id, foreign_id = sources
    page = _reviews(
        review_api,
        **CHART,
        sentiment="positive",
        point_ids=[CSV_POINT, FOREIGN_POINT],
        source_ids=[csv_id, parser_id, foreign_id],
    )
    assert page["total"] == 2
    assert [(item["date"], item["text"]) for item in page["items"]] == [
        ("2026-11-29", "Хороший сервис"),
        ("2026-11-24", "Хороший кофе"),
    ]


@pytest.mark.parametrize(
    "filters",
    [
        {"chart_date_from": "2026-11-01", "chart_date_to": "2026-11-23"},
        {"point_ids": [FOREIGN_POINT]},
        {"source_ids": [uuid4()]},
    ],
)
def test_reviews_return_empty_page_for_empty_selection(review_api, sources, filters):
    assert _reviews(review_api, **filters) == {"items": [], "total": 0, "limit": 50, "offset": 0}
    assert _reviews(review_api, source_ids=[sources[2]])["total"] == 0


@pytest.mark.parametrize(
    ("sort", "ratings"),
    [
        ("rating", [2, 3, 4, 5, 5, None, None, None]),
        ("-rating", [5, 5, 4, 3, 2, None, None, None]),
    ],
)
def test_reviews_sort_by_rating_with_nulls_last_and_paginate_stably(
    review_api, sources, sort, ratings
):
    items = _reviews(review_api, sort=sort)["items"]
    assert [item["rating"] for item in items] == ratings
    for rating in {5, None}:
        ids = [item["id"] for item in items if item["rating"] == rating]
        assert ids == sorted(ids)
    for start in range(0, len(items), 2):
        page = _reviews(review_api, sort=sort, limit=2, offset=start)
        assert page == {"items": items[start : start + 2], "total": 8, "limit": 2, "offset": start}
    assert _reviews(review_api, sort=sort, limit=2, offset=8) == {
        "items": [],
        "total": 8,
        "limit": 2,
        "offset": 8,
    }


def test_reviews_default_to_recent_first(review_api, sources):
    items = _reviews(review_api)["items"]
    dates = [item["date"] for item in items]
    assert dates == sorted(dates, reverse=True)
    assert _reviews(review_api, sort="date")["items"][0]["date"] == "2026-11-24"
    same_day_ids = [item["id"] for item in items if item["date"] == "2026-11-29"]
    assert same_day_ids == sorted(same_day_ids)


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"point_ids": "invalid"}, "point_ids.0"),
        ({"date_from": "2026-12-14"}, "date_to"),
        ({"chart_date_from": "2026-11-23"}, "chart_date_to"),
        ({"chart_date_to": "2026-11-29"}, "chart_date_to"),
        ({"chart_date_from": "2026-11-29", "chart_date_to": "2026-11-23"}, "chart_date_to"),
        ({"chart_date_from": "20261123", "chart_date_to": "2026-11-29"}, "chart_date_from"),
        ({"sentiment": "all"}, "sentiment"),
        ({"sort": "name"}, "sort"),
        ({"limit": 201}, "limit"),
        ({"offset": -1}, "offset"),
    ],
)
def test_reviews_validate_filters(env, params, field):
    app = create_app()
    app.dependency_overrides[get_scope] = object
    response = TestClient(app).get("/reviews", params=PERIOD | params)
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]["fields"][0]["field"] == field
