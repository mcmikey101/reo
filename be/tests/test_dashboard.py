import json
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_scope
from app.main import create_app
from app.models import Review, ReviewSentiment, Source
from app.schemas import review_selection
from app.scope import OrgScope
from app.seed import DEMO_ORG_ID, OTHER_ORG_ID, POINTS
from app.services.dashboard_forecast import _cached_forecast
from app.services.imports import import_csv

CSV_POINT, PARSER_POINT, *_ = [p["id"] for p in POINTS if p["organization_id"] == DEMO_ORG_ID]
FOREIGN_POINT = next(p["id"] for p in POINTS if p["organization_id"] == OTHER_ORG_ID)
PERIOD = {"date_from": "2026-11-24", "date_to": "2026-12-13"}


def _parser_review(db: Session, point_id: UUID, *, score: float) -> UUID:
    source = Source(point_id=point_id, kind="parser", name="Площадка")
    db.add(source)
    db.flush()
    review = Review(
        source_id=source.id,
        date=date(2026, 12, 13),
        text="Отзыв с площадки",
        rating=4,
        dedup_key="external-1",
        external_id="1",
    )
    db.add(review)
    db.flush()
    db.add(
        ReviewSentiment(
            review_id=review.id,
            status="done",
            label="positive",
            score=score,
        )
    )
    return source.id


@pytest.fixture
def sources(review_db):
    db = review_db
    scope = OrgScope(db, DEMO_ORG_ID)
    first = import_csv(
        scope,
        CSV_POINT,
        (
            "date,text,rating\n"
            "2026-11-23,До начала,1\n"
            "2026-11-24,Позитив,5\n"
            "2026-11-29,Ещё позитив,4\n"
            "2026-11-30,Негатив,2\n"
            "2026-12-01,Ожидает,\n"
        ).encode(),
    )
    second = import_csv(
        scope,
        CSV_POINT,
        (
            "date,text,rating\n"
            "2026-11-24,Позитив,5\n"
            "2026-11-30,Нейтрально,3\n"
            "2026-12-03,Ошибка,\n"
            "2026-12-06,Пропущен,4\n"
            "2026-12-14,За концом,1\n"
        ).encode(),
    )
    assert second.source_id == first.source_id
    assert second.duplicates == 1

    results = {
        "До начала": ("done", "negative", -1.0),
        "Позитив": ("done", "positive", 1.0),
        "Ещё позитив": ("done", "positive", 1.0),
        "Негатив": ("done", "negative", -1.0),
        "Нейтрально": ("done", "neutral", 0.0),
        "Ошибка": ("error", None, None),
        "Пропущен": ("skipped", None, None),
        "За концом": ("done", "negative", -1.0),
    }
    for review in db.scalars(select(Review).where(Review.source_id == first.source_id)):
        if review.text in results:
            status, label, score = results[review.text]
            db.add(ReviewSentiment(review_id=review.id, status=status, label=label, score=score))
    parser_id = _parser_review(db, PARSER_POINT, score=0.5)
    foreign_id = _parser_review(db, FOREIGN_POINT, score=1.0)
    db.commit()
    return first.source_id, parser_id, foreign_id


def _dashboard(api: TestClient, **params):
    response = api.get("/dashboard", params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def forecast_ml(monkeypatch):
    _cached_forecast.cache_clear()
    monkeypatch.setattr("app.services.dashboard_forecast.monotonic", lambda: 100.0)

    def install(handler):
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(
            httpx.HTTPTransport,
            "handle_request",
            lambda _, request: transport.handle_request(request),
        )

    yield install
    _cached_forecast.cache_clear()


def _forecast_response(body, status="insufficient_data"):
    has_prediction = status in ("ok", "partial")
    has_seasonality = status == "ok"
    last_week = date.fromisoformat(body["series"][-1]["period"])
    points = [
        {
            "period": (last_week + timedelta(weeks=week)).isoformat(),
            "index": 66.0,
            "lo": 60.0,
            "hi": 72.0,
        }
        for week in range(1, body["horizon"] + 1)
    ]
    return {
        "model_version": "fc-test",
        "status": status,
        "history": [
            {
                "period": week["period"],
                "n": week["n"],
                "index": 50 * (1 + week["score_sum"] / week["n"]) if week["n"] else None,
                "trend": 65.0 if has_prediction else None,
                "seasonal": -1.5 if has_seasonality else None,
            }
            for week in body["series"]
        ],
        "trend": {
            "available": has_prediction,
            "direction": "up" if has_prediction else None,
            "change_per_period": 0.4 if has_prediction else None,
            "reason": None if has_prediction else "too_sparse",
        },
        "seasonality": {
            "available": has_seasonality,
            "period": 52 if has_seasonality else None,
            "reason": None if has_seasonality else "history_too_short",
        },
        "forecast": {
            "available": has_prediction,
            "model": "test" if has_prediction else None,
            "points": points if has_prediction else [],
            "reason": None if has_prediction else "history_too_short",
        },
    }


def test_forecast_extends_history_with_same_filters(review_api, review_db, sources, forecast_ml):
    csv_id, parser_id, foreign_id = sources
    for source_id, score in ((csv_id, 0.75), (parser_id, 0.25), (foreign_id, -1.0)):
        review = Review(
            source_id=source_id,
            date=date(2026, 9, 21),
            text="Ранний отзыв",
            dedup_key="early-review",
        )
        review_db.add(review)
        review_db.flush()
        review_db.add(ReviewSentiment(review_id=review.id, status="done", score=score))
    review_db.commit()
    requests = []

    def respond(request):
        assert request.method == "POST"
        assert request.url.path == "/v1/forecast"
        assert not review_db.in_transaction()
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(200, json=_forecast_response(body))

    forecast_ml(respond)
    dashboard = _dashboard(
        review_api,
        **PERIOD,
        point_ids=[CSV_POINT, FOREIGN_POINT],
        source_ids=[csv_id, parser_id, foreign_id],
    )

    series = requests[0]["series"]
    assert requests == [{"granularity": "week", "horizon": 4, "interval": 0.8, "series": series}]
    assert len(series) == 12
    assert series[0] == {"period": "2026-09-21", "n": 1, "score_sum": 0.75}
    assert series[1] == {"period": "2026-09-28", "n": 0, "score_sum": 0.0}
    assert series[-3:] == [
        {"period": "2026-11-23", "n": 3, "score_sum": 1.0},
        {"period": "2026-11-30", "n": 2, "score_sum": -1.0},
        {"period": "2026-12-07", "n": 0, "score_sum": 0.0},
    ]
    assert dashboard["kpis"]["reviews_count"] == 7
    assert dashboard["kpis"]["satisfaction_index"] == 62.5
    assert dashboard["weekly"][0]["processed_reviews_count"] == 2
    forecast = dashboard["forecast"]
    assert forecast["status"] == "insufficient_data"
    assert forecast["trend"]["reason"] == "too_sparse"
    assert forecast["prediction"]["points"] == []
    assert forecast["history"] == [
        {"period": "2026-11-23", "n": 2, "index": 100.0, "trend": None, "seasonal": None},
        {"period": "2026-11-30", "n": 2, "index": 25.0, "trend": None, "seasonal": None},
        {"period": "2026-12-07", "n": 0, "index": None, "trend": None, "seasonal": None},
    ]


@pytest.mark.parametrize(("older_week", "expected_weeks"), [(12, 13), (29, 12)])
def test_forecast_extends_short_history_only_when_dense_enough(
    review_api, review_db, sources, forecast_ml, older_week, expected_weeks
):
    _, parser_id, _ = sources
    last_monday = date(2026, 12, 7)
    for offset in (1, *range(3, 12), older_week):
        review = Review(
            source_id=parser_id,
            date=last_monday - timedelta(weeks=offset),
            text="Ранний обработанный отзыв",
            dedup_key=f"early-{offset}",
            external_id=f"early-{offset}",
        )
        review_db.add(review)
        review_db.flush()
        review_db.add(ReviewSentiment(review_id=review.id, status="done", score=0.5))
    review_db.commit()
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        response = _forecast_response(body, "partial")
        if sum(week["n"] > 0 for week in body["series"]) < 12:
            response["forecast"] = {
                "available": False,
                "model": None,
                "points": [],
                "reason": "history_too_short",
            }
        return httpx.Response(200, json=response)

    forecast_ml(respond)
    dashboard = _dashboard(
        review_api, date_from="2026-12-07", date_to="2026-12-13", source_ids=[parser_id]
    )

    (request,) = requests
    series = request["series"]
    assert len(series) == expected_weeks
    assert series[0]["period"] == (last_monday - timedelta(weeks=expected_weeks - 1)).isoformat()
    assert series[-3] == {"period": "2026-11-23", "n": 0, "score_sum": 0.0}
    assert sum(week["n"] > 0 for week in series) == expected_weeks - 1
    assert dashboard["forecast"]["prediction"]["available"] is (older_week == 12)
    assert dashboard["kpis"]["reviews_count"] == 1
    assert dashboard["weekly"] == [
        {"week_start": "2026-12-07", "processed_reviews_count": 1, "score_sum": 0.5}
    ]


@pytest.mark.parametrize("status", ["ok", "partial"])
def test_forecast_returns_available_curves_and_interval(review_api, sources, forecast_ml, status):
    def respond(request):
        body = json.loads(request.content)
        assert body["series"][0]["period"] == "2024-12-02"
        assert body["series"][-1]["period"] == "2026-12-07"
        assert body["series"][-1]["n"] == 0  # Отзыв от 13 декабря за пределами выборки.
        return httpx.Response(200, json=_forecast_response(body, status))

    forecast_ml(respond)
    dashboard = _dashboard(review_api, date_from="2024-12-03", date_to="2026-12-11")
    forecast = dashboard["forecast"]
    assert forecast["status"] == status
    assert forecast["model_version"] == "fc-test"
    assert forecast["trend"]["direction"] == "up"
    assert forecast["seasonality"]["available"] is (status == "ok")
    assert forecast["history"][-2]["trend"] == 65.0
    assert forecast["history"][-2]["seasonal"] == (-1.5 if status == "ok" else None)
    assert forecast["prediction"]["available"] is True
    assert [point["period"] for point in forecast["prediction"]["points"]] == [
        "2026-12-14",
        "2026-12-21",
        "2026-12-28",
        "2027-01-04",
    ]
    assert forecast["prediction"]["points"][0] == {
        "period": "2026-12-14",
        "index": 66.0,
        "lo": 60.0,
        "hi": 72.0,
    }


@pytest.mark.parametrize(
    "issue", ["timeout", "http", "json", "history", "interval", "future", "horizon"]
)
def test_forecast_failure_preserves_facts_and_can_recover(review_api, sources, forecast_ml, issue):
    requests = 0

    def respond(request):
        nonlocal requests
        requests += 1
        if requests == 1:
            if issue == "timeout":
                raise httpx.ReadTimeout("ML не ответил", request=request)
            if issue == "http":
                return httpx.Response(503)
            if issue == "json":
                return httpx.Response(200, content=b"not json")
        body = _forecast_response(json.loads(request.content), "partial")
        if requests == 1:
            if issue == "history":
                body["history"].pop()
            if issue == "interval":
                body["forecast"]["points"][0]["lo"] = 80.0
            if issue == "future":
                body["forecast"]["points"][0]["period"] = body["history"][-1]["period"]
            if issue == "horizon":
                body["forecast"]["points"].pop()
        return httpx.Response(200, json=body)

    forecast_ml(respond)
    failed = _dashboard(review_api, **PERIOD)
    unavailable = failed.pop("forecast")
    assert unavailable["status"] == "error"
    assert unavailable["reason"] == "ml_unavailable"
    assert unavailable["history"][0]["index"] == 100.0
    assert unavailable["history"][0]["trend"] is None
    assert all(
        not unavailable[name]["available"] for name in ("trend", "seasonality", "prediction")
    )

    recovered = _dashboard(review_api, **PERIOD)
    assert recovered.pop("forecast")["status"] == "partial"
    assert recovered == failed
    assert requests == 2


def test_forecast_cache_uses_filters_and_the_latest_aggregates(
    review_api, review_db, sources, forecast_ml
):
    csv_id, parser_id, _ = sources
    series = []

    def respond(request):
        body = json.loads(request.content)
        series.append(body["series"])
        return httpx.Response(200, json=_forecast_response(body))

    forecast_ml(respond)
    _dashboard(review_api, **PERIOD, source_ids=[csv_id, parser_id])
    _dashboard(review_api, **PERIOD, source_ids=[parser_id, csv_id, csv_id])
    assert len(series) == 1

    review_id = review_db.scalar(select(Review.id).where(Review.text == "Позитив"))
    review_db.get(ReviewSentiment, review_id).score = 0.5
    review_db.commit()
    _dashboard(review_api, **PERIOD, source_ids=[csv_id, parser_id])
    assert len(series) == 2
    assert series[1][-3]["score_sum"] == series[0][-3]["score_sum"] - 0.5


def test_forecast_sends_empty_week_at_lower_date_boundary(review_api, forecast_ml):
    def respond(request):
        body = json.loads(request.content)
        assert body["series"] == [{"period": "0001-01-01", "n": 0, "score_sum": 0.0}]
        return httpx.Response(200, json=_forecast_response(body))

    forecast_ml(respond)
    dashboard = _dashboard(review_api, date_to="0001-01-02")
    assert dashboard["kpis"]["reviews_count"] == 0
    assert dashboard["forecast"]["status"] == "insufficient_data"
    assert dashboard["forecast"]["history"][0]["index"] is None


def test_forecast_reports_date_limit_without_calling_ml(review_api, review_db, forecast_ml):
    source_id = _parser_review(review_db, PARSER_POINT, score=0.5)
    review = review_db.scalar(select(Review).where(Review.source_id == source_id))
    review.date = date.max
    review_db.commit()

    def unexpected_request(request):
        pytest.fail(f"Недопустимый горизонт отправлен в ML: {request.url}")

    forecast_ml(unexpected_request)
    dashboard = _dashboard(review_api, date_from="9999-12-28", date_to="9999-12-31")

    assert dashboard["kpis"]["reviews_count"] == 1
    forecast = dashboard["forecast"]
    assert forecast["status"] == "error"
    assert forecast["reason"] == "forecast_date_out_of_range"
    assert forecast["history"] == [
        {"period": "9999-12-27", "n": 1, "index": 75.0, "trend": None, "seasonal": None}
    ]
    for component in ("trend", "seasonality", "prediction"):
        assert forecast[component]["available"] is False
        assert forecast[component]["reason"] == "forecast_date_out_of_range"
    assert forecast["prediction"]["points"] == []


def test_dashboard_aggregates_multiple_imports_and_a_parser_source(review_api, sources):
    dashboard = _dashboard(review_api, **PERIOD)

    assert dashboard["filters"] == PERIOD | {"point_ids": [], "source_ids": []}
    assert dashboard["kpis"] == {
        "reviews_count": 8,
        "processed_reviews_count": 5,
        "satisfaction_index": pytest.approx(65.0),
        "average_rating": pytest.approx(22 / 6),
        "ratings_count": 6,
        "positive_share_pct": 60.0,
        "negative_share_pct": 20.0,
    }
    assert dashboard["sentiment_counts"] == {"positive": 3, "neutral": 1, "negative": 1}
    assert dashboard["weekly"] == [
        {"week_start": "2026-11-23", "processed_reviews_count": 2, "score_sum": 2.0},
        {"week_start": "2026-11-30", "processed_reviews_count": 2, "score_sum": -1.0},
        {"week_start": "2026-12-07", "processed_reviews_count": 1, "score_sum": 0.5},
    ]


def test_dashboard_combines_filters_and_excludes_other_organizations(review_api, sources):
    csv_id, parser_id, foreign_id = sources
    dashboard = _dashboard(
        review_api,
        **PERIOD,
        point_ids=[CSV_POINT, FOREIGN_POINT],
        source_ids=[csv_id, parser_id, foreign_id, uuid4()],
    )
    assert dashboard["kpis"]["reviews_count"] == 7
    assert dashboard["kpis"]["satisfaction_index"] == 62.5
    assert dashboard["weekly"][-1] == {
        "week_start": "2026-12-07",
        "processed_reviews_count": 0,
        "score_sum": 0.0,
    }

    parser_only = _dashboard(review_api, **PERIOD, source_ids=[parser_id, foreign_id])
    assert parser_only["kpis"]["reviews_count"] == 1
    assert parser_only["kpis"]["satisfaction_index"] == 75.0
    assert _dashboard(review_api, **PERIOD, point_ids=[FOREIGN_POINT])["kpis"]["reviews_count"] == 0
    assert _dashboard(review_api, **PERIOD, source_ids=[foreign_id])["kpis"]["reviews_count"] == 0


@pytest.mark.parametrize(("day", "reviews_count"), [("2026-12-01", 1), ("2026-12-02", 0)])
def test_dashboard_without_processed_reviews(review_api, sources, day, reviews_count):
    dashboard = _dashboard(review_api, date_from=day, date_to=day)
    assert dashboard["kpis"] == {
        "reviews_count": reviews_count,
        "processed_reviews_count": 0,
        "satisfaction_index": None,
        "average_rating": None,
        "ratings_count": 0,
        "positive_share_pct": None,
        "negative_share_pct": None,
    }
    assert dashboard["sentiment_counts"] == {"positive": 0, "neutral": 0, "negative": 0}
    assert dashboard["weekly"] == [
        {"week_start": "2026-11-30", "processed_reviews_count": 0, "score_sum": 0.0}
    ]


def test_dashboard_defaults_use_moscow_dates(review_api, monkeypatch):
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 13, 22, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(review_selection, "datetime", FrozenDateTime)
    filters = _dashboard(review_api)["filters"]
    assert filters == {
        "point_ids": [],
        "source_ids": [],
        "date_from": "2026-11-15",
        "date_to": "2026-12-14",
    }
    assert _dashboard(review_api, date_to="2026-11-30")["filters"]["date_from"] == "2026-11-01"
    assert _dashboard(review_api, date_from="2026-12-13")["filters"]["date_to"] == "2026-12-14"


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"point_ids": "invalid"}, "point_ids.0"),
        ({"source_ids": "invalid"}, "source_ids.0"),
        ({"date_from": "20261124"}, "date_from"),
        ({"date_to": "2026-02-30"}, "date_to"),
        ({"date_from": "2026-11-30", "date_to": "2026-11-24"}, "date_to"),
    ],
)
def test_dashboard_validates_filters(env, params, field):
    app = create_app()
    app.dependency_overrides[get_scope] = object
    response = TestClient(app).get("/dashboard", params=params)
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]["fields"][0]["field"] == field
