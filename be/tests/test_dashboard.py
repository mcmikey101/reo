from collections.abc import Iterator
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_scope
from app.main import create_app
from app.models import Review, ReviewSentiment, Source
from app.schemas import dashboard as dashboard_schemas
from app.scope import OrgScope
from app.seed import DEMO_ORG_ID, OTHER_ORG_ID, POINTS, seed
from app.services.imports import import_csv

CSV_POINT, PARSER_POINT, *_ = [p["id"] for p in POINTS if p["organization_id"] == DEMO_ORG_ID]
FOREIGN_POINT = next(p["id"] for p in POINTS if p["organization_id"] == OTHER_ORG_ID)
PERIOD = {"date_from": "2026-11-24", "date_to": "2026-12-13"}


@pytest.fixture(scope="module")
def engine(database_url, alembic_config):
    command.upgrade(alembic_config, "head")
    engine = create_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine) -> Iterator[Session]:
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
            seed(session)
            session.commit()
            yield session
        transaction.rollback()


@pytest.fixture
def api(env, db):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:
        yield client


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
def sources(db):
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


def test_dashboard_aggregates_multiple_imports_and_a_parser_source(api, sources):
    dashboard = _dashboard(api, **PERIOD)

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


def test_dashboard_combines_filters_and_excludes_other_organizations(api, sources):
    csv_id, parser_id, foreign_id = sources
    dashboard = _dashboard(
        api,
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

    parser_only = _dashboard(api, **PERIOD, source_ids=[parser_id, foreign_id])
    assert parser_only["kpis"]["reviews_count"] == 1
    assert parser_only["kpis"]["satisfaction_index"] == 75.0
    assert _dashboard(api, **PERIOD, point_ids=[FOREIGN_POINT])["kpis"]["reviews_count"] == 0
    assert _dashboard(api, **PERIOD, source_ids=[foreign_id])["kpis"]["reviews_count"] == 0


@pytest.mark.parametrize(("day", "reviews_count"), [("2026-12-01", 1), ("2026-12-02", 0)])
def test_dashboard_without_processed_reviews(api, sources, day, reviews_count):
    dashboard = _dashboard(api, date_from=day, date_to=day)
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


def test_dashboard_defaults_use_moscow_dates(api, monkeypatch):
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 13, 22, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(dashboard_schemas, "datetime", FrozenDateTime)
    filters = _dashboard(api)["filters"]
    assert filters == {
        "point_ids": [],
        "source_ids": [],
        "date_from": "2026-11-15",
        "date_to": "2026-12-14",
    }
    assert _dashboard(api, date_to="2026-11-30")["filters"]["date_from"] == "2026-11-01"
    assert _dashboard(api, date_from="2026-12-13")["filters"]["date_to"] == "2026-12-14"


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
