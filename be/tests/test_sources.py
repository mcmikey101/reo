import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from threading import Barrier, Event
from urllib.error import HTTPError
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session
from test_yandex_reviews_probe import CARD_URL, SHORT_URL, make_page, make_review

from app.clients import ml, yandex_maps
from app.deps import get_current_user
from app.errors import NotFoundError
from app.main import create_app
from app.models import Organization, Point, Review, ReviewSentiment, Source, User
from app.scope import OrgScope
from app.services import sources
from app.services.sentiment import analyze_source
from app.services.sources import run_collection


def sentiment_response(request):
    assert (request.method, request.url.path) == ("POST", "/v1/sentiment")
    batch = json.loads(request.content)["reviews"]
    return httpx.Response(
        200,
        json={
            "model_version": "test",
            "results": [
                {
                    "id": review["id"],
                    "status": "ok",
                    "reason": None,
                    "method": "model" if review["text"] else "rating",
                    "label": "positive",
                    "probs": {"pos": 0.75, "neu": 0, "neg": 0.25}
                    if review["text"]
                    else {"pos": 1, "neu": 0, "neg": 0},
                    "score": 0.5 if review["text"] else 1,
                }
                for review in batch
            ],
        },
    )


@pytest.fixture
def stub_ml(monkeypatch):
    def install(handler):
        def make_client(**kwargs):
            return httpx.Client(**kwargs, transport=httpx.MockTransport(handler))

        monkeypatch.setattr(sources, "Client", make_client)

    install(sentiment_response)
    return install


@pytest.fixture
def sources_api(review_engine, database_url, env, stub_ml):
    # Сборщик открывает свою сессию. Точки должны быть зафиксированы до запроса.
    env(DATABASE_URL=database_url)
    own_org, other_org, own_point, other_point = (uuid4() for _ in range(4))
    with Session(review_engine) as db, db.begin():
        db.add_all(
            [Organization(id=own_org, name="Своя"), Organization(id=other_org, name="Чужая")]
        )
        db.flush()
        db.add_all(
            [
                Point(id=own_point, organization_id=own_org, name="Своя", address="Адрес 1"),
                Point(id=other_point, organization_id=other_org, name="Чужая", address="Адрес 2"),
                Source(id=other_point, point_id=other_point, kind="csv", name="Импорт CSV"),
            ]
        )

    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: User(organization_id=own_org)
    try:
        with TestClient(app) as client:
            yield client, own_org, str(own_point), str(other_point)
    finally:
        with review_engine.begin() as connection:
            connection.execute(
                delete(Organization).where(Organization.id.in_((own_org, other_org)))
            )


def connect(client, point_id, url=CARD_URL):
    return client.post(
        "/sources", json={"point_id": point_id, "platform": "yandex_maps", "url": url}
    )


def test_connect_collect_again_and_analyze(sources_api, review_engine, monkeypatch, stub_ml):
    client, own_org, point, _ = sources_api
    rows = [make_review()]
    monkeypatch.setattr(yandex_maps, "read_short_redirect", lambda _: CARD_URL)
    monkeypatch.setattr(
        yandex_maps,
        "fetch_html",
        lambda _, page: make_page(rows, number=page, offset=0, pages=1, total=len(rows)),
    )
    sent_ids = []

    def track_requests(request):
        sent_ids.extend(review["id"] for review in json.loads(request.content)["reviews"])
        return sentiment_response(request)

    stub_ml(track_requests)

    created = connect(client, point, SHORT_URL)
    assert created.status_code == 201
    assert created.json()["status"] == "collecting"
    assert created.json()["analysis"] == {"status": "pending", "error": None}
    source_id = created.json()["id"]
    source_path = f"/sources/{source_id}"
    collected = client.get(source_path).json()
    assert collected["status"] == "ok"
    assert collected["url"] == CARD_URL
    assert collected["reviews_count"] == 1
    assert collected["analysis"] == {"status": "done", "error": None}
    assert collected["last_collected_at"].endswith("Z")

    duplicate_source = connect(client, point)
    assert duplicate_source.status_code == 409
    assert duplicate_source.json()["error"]["details"] == {"source_id": source_id}
    assert client.post(f"{source_path}/collect").status_code == 202
    assert client.get(source_path).json() == collected
    rows[:] = [
        make_review(text="Изменённый старый отзыв"),
        make_review(reviewId="review-2", text=None),
        make_review(reviewId="review-3", text=None, rating=None, author=None),
    ]
    assert client.post(f"{source_path}/collect").status_code == 202
    listed = client.get("/sources", params={"point_id": point, "status": "ok"}).json()
    assert listed["total"] == 1
    assert listed["items"][0]["reviews_count"] == 2
    assert listed["items"][0]["last_collected_at"] > collected["last_collected_at"]

    with Session(review_engine) as db:
        results = db.execute(
            select(Review, ReviewSentiment)
            .join(ReviewSentiment)
            .where(Review.source_id == UUID(source_id))
            .order_by(Review.external_id)
        ).all()
        assert [(r.import_id, r.date, r.text, r.rating) for r, _ in results] == [
            (None, date(2024, 12, 1), "Быстро\nобслужили", 5),
            (None, date(2024, 12, 1), None, 5),
        ]
        assert "reviews%5BpublicId%5D=author-1" in results[0][0].url
        assert [(s.status, s.method, s.score, s.model_version) for _, s in results] == [
            ("done", "model", 0.5, "test"),
            ("done", "rating", 1, "test"),
        ]
        review_ids = [str(review.id) for review, _ in results]

    dashboard = client.get(
        "/dashboard",
        params={"source_ids": source_id, "date_from": "2024-12-01", "date_to": "2024-12-01"},
    ).json()
    assert dashboard["kpis"]["reviews_count"] == 2
    assert dashboard["kpis"]["processed_reviews_count"] == 2
    assert dashboard["kpis"]["satisfaction_index"] == 87.5

    with (
        Session(review_engine) as db,
        httpx.Client(
            base_url="http://ml", transport=httpx.MockTransport(track_requests)
        ) as ml_client,
    ):
        scope = OrgScope(db, own_org)
        with pytest.raises(NotFoundError):
            analyze_source(OrgScope(db, uuid4()), UUID(source_id), ml_client)
        result = analyze_source(scope, UUID(source_id), ml_client)
        assert (result.done, result.skipped, result.error) == (2, 0, 0)
        assert analyze_source(scope, UUID(source_id), ml_client) == result
        assert sent_ids == review_ids


def test_repeat_failed_analysis_without_collecting(
    sources_api, review_engine, monkeypatch, stub_ml
):
    client, _, point, _ = sources_api
    rows = [make_review()]
    downloads = []

    def fetch(*_):
        downloads.append(len(rows))
        return make_page(rows, number=1, offset=0, pages=1, total=len(rows))

    monkeypatch.setattr(yandex_maps, "fetch_html", fetch)
    source_id = connect(client, point).json()["id"]
    path = f"/sources/{source_id}"
    rows.append(make_review(reviewId="review-2", text="Новый отзыв"))
    delays = []
    monkeypatch.setattr(ml, "sleep", delays.append)
    stub_ml(lambda _: httpx.Response(503))

    assert client.post(f"{path}/collect").status_code == 202
    failed = client.get(path).json()
    assert (failed["status"], failed["last_error"], failed["reviews_count"]) == ("ok", None, 2)
    assert failed["analysis"] == {
        "status": "error",
        "error": "Не удалось обработать часть или все отзывы",
    }
    assert delays == [1, 4, 16]
    with Session(review_engine) as db:
        persisted = db.execute(
            select(Review.id, ReviewSentiment.status, ReviewSentiment.reason, ReviewSentiment.score)
            .join(ReviewSentiment)
            .where(Review.source_id == UUID(source_id))
            .order_by(Review.external_id)
        ).all()
        assert [tuple(row[1:]) for row in persisted] == [
            ("done", None, 0.5),
            ("error", "ml_http_503", None),
        ]
        failed_review_id = str(persisted[1].id)

    retried_ids = []

    def track_retry(request):
        retried_ids.extend(review["id"] for review in json.loads(request.content)["reviews"])
        return sentiment_response(request)

    stub_ml(track_retry)
    started = client.post(f"{path}/analysis")
    assert started.status_code == 202
    assert started.json()["analysis"] == {"status": "running", "error": None}
    complete = client.get(path).json()
    assert complete == {**failed, "analysis": {"status": "done", "error": None}}
    repeated = client.post(f"{path}/analysis")
    assert repeated.status_code == 200
    assert repeated.json() == complete
    assert retried_ids == [failed_review_id]
    assert downloads == [1, 2]


def test_collection_is_available_when_analysis_workers_are_busy(
    sources_api, review_engine, monkeypatch, stub_ml
):
    client, own_org, _, _ = sources_api
    points = [uuid4() for _ in range(5)]
    with Session(review_engine) as db, db.begin():
        db.add_all(
            Point(id=point, organization_id=own_org, name=f"Точка {i}", address=f"Адрес {i}")
            for i, point in enumerate(points)
        )

    monkeypatch.setattr(
        yandex_maps,
        "fetch_html",
        lambda *_: make_page([make_review()], number=1, offset=0, pages=1, total=1),
    )
    ml_started, release_ml, collected = Barrier(5), Event(), Event()

    def hold_ml(request):
        if not release_ml.is_set():
            ml_started.wait(10)
            assert release_ml.wait(10)
        return sentiment_response(request)

    stub_ml(hold_ml)
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = [pool.submit(connect, client, str(point)) for point in points[:4]]
        try:
            ml_started.wait(10)

            def track_collection(*args):
                result = run_collection(*args)
                collected.set()
                return result

            monkeypatch.setattr(sources, "run_collection", track_collection)
            jobs.append(pool.submit(connect, client, str(points[4])))
            assert collected.wait(5)
            [source] = client.get("/sources", params={"point_id": str(points[4])}).json()["items"]
            assert (source["status"], source["reviews_count"]) == ("ok", 1)
            assert source["analysis"]["status"] == "pending"
            response = client.post(f"/sources/{source['id']}/analysis")
            assert (response.status_code, response.json()["error"]["code"]) == (
                503,
                "analysis_busy",
            )
        finally:
            release_ml.set()
        assert [job.result(timeout=5).status_code for job in jobs] == [201] * 5

    assert client.get(f"/sources/{source['id']}").json()["analysis"]["status"] == "done"


@pytest.mark.parametrize("first_status", ["skipped", "error"])
def test_collection_adds_reviews_before_analysis_cursor(
    sources_api, review_engine, monkeypatch, stub_ml, first_status
):
    client, _, point, _ = sources_api
    source_id = uuid4()
    legacy_review_id = UUID(int=2**128 - 1)
    with Session(review_engine) as db, db.begin():
        db.add(
            Source(
                id=source_id,
                point_id=UUID(point),
                kind="parser",
                name="Яндекс Карты",
                platform="yandex_maps",
                url=CARD_URL,
            )
        )
        db.flush()
        db.add(
            Review(
                id=legacy_review_id,
                source_id=source_id,
                date=date(2024, 12, 1),
                dedup_key="legacy",
            )
        )

    monkeypatch.setattr(
        yandex_maps,
        "fetch_html",
        lambda *_: make_page([make_review()], number=1, offset=0, pages=1, total=1),
    )
    started, release = Event(), Event()
    sent_ids = []

    def hold_first_batch(request):
        ids = [review["id"] for review in json.loads(request.content)["reviews"]]
        sent_ids.extend(ids)
        if ids == [str(legacy_review_id)]:
            started.set()
            assert release.wait(10)
            if first_status == "error":
                return httpx.Response(422)
            return httpx.Response(
                200,
                json={
                    "model_version": "test",
                    "results": [
                        {
                            "id": ids[0],
                            "status": "skipped",
                            "reason": "no_text_no_rating",
                            "method": None,
                            "label": None,
                            "probs": None,
                            "score": None,
                        }
                    ],
                },
            )
        return sentiment_response(request)

    stub_ml(hold_first_batch)
    path = f"/sources/{source_id}"
    assert client.get(path).json()["analysis"]["status"] == "pending"
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, f"{path}/analysis")
        try:
            assert started.wait(5)
            assert client.post(f"{path}/analysis").status_code == 202
            assert client.post(f"{path}/collect").status_code == 202
            current = client.get(path).json()
            assert current["reviews_count"] == 2
            assert current["analysis"]["status"] == "running"
            assert sent_ids == [str(legacy_review_id)]
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 202

    expected_status = "error" if first_status == "error" else "done"
    assert client.get(path).json()["analysis"]["status"] == expected_status
    with Session(review_engine) as db:
        results = db.execute(
            select(Review.id, ReviewSentiment.status, ReviewSentiment.score)
            .join(ReviewSentiment)
            .where(Review.source_id == source_id)
            .order_by(Review.id.desc())
        ).all()
        assert [str(row.id) for row in results] == sent_ids
        assert [tuple(row[1:]) for row in results] == [(first_status, None), ("done", 0.5)]


def test_interrupted_analysis_can_be_replaced(sources_api, review_engine, monkeypatch, stub_ml):
    client, _, point, _ = sources_api
    monkeypatch.setattr(
        yandex_maps,
        "fetch_html",
        lambda *_: make_page([make_review()], number=1, offset=0, pages=1, total=1),
    )
    started, release = Event(), Event()

    def hold_first_batch(request):
        started.set()
        assert release.wait(10)
        return sentiment_response(request)

    stub_ml(hold_first_batch)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(connect, client, point)
        try:
            assert started.wait(5)
            current = client.get("/sources").json()["items"][0]
            assert current["status"] == "ok"
            assert current["analysis"]["status"] == "running"
            path = f"/sources/{current['id']}"
            with review_engine.begin() as db:
                db.execute(
                    update(Source)
                    .where(Source.id == UUID(current["id"]))
                    .values(analysis_lease_until=datetime.now(UTC) - timedelta(minutes=1))
                )
            assert client.get(path).json()["analysis"] == {
                "status": "error",
                "error": "Анализ прервался. Запустите его снова",
            }
            stub_ml(sentiment_response)
            assert client.post(f"{path}/analysis").status_code == 202
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 201

    assert client.get(path).json()["analysis"] == {"status": "done", "error": None}


def test_failed_collection_preserves_data_and_can_retry(sources_api, monkeypatch):
    client, _, point, _ = sources_api
    monkeypatch.setattr(
        yandex_maps,
        "fetch_html",
        lambda *_: make_page([make_review()], number=1, offset=0, pages=1, total=1),
    )
    source_id = connect(client, point).json()["id"]
    source_path = f"/sources/{source_id}"
    before = client.get(source_path).json()
    fetch_success = yandex_maps.fetch_html

    def fetch_error(url, page):
        if page == 1:
            return make_page(
                [make_review(reviewId="review-2")], number=1, offset=0, pages=2, total=2
            )
        raise HTTPError(url, 503, "Unavailable", None, None)

    monkeypatch.setattr(yandex_maps, "fetch_html", fetch_error)
    assert client.post(f"{source_path}/collect").status_code == 202
    assert client.get(source_path).json() == {
        **before,
        "status": "error",
        "last_error": "Яндекс Карты вернули HTTP 503",
    }

    monkeypatch.setattr(yandex_maps, "fetch_html", fetch_success)
    assert client.post(f"{source_path}/collect").json()["last_error"] is None
    assert client.get(source_path).json() == before


def test_can_replace_url_after_failed_first_collection(sources_api, monkeypatch):
    client, _, point, other_point = sources_api

    def missing_card(url, _):
        raise HTTPError(url, 404, "Not Found", None, None)

    monkeypatch.setattr(yandex_maps, "fetch_html", missing_card)
    broken_url = "https://yandex.com/maps/org/missing/999/reviews/"
    created = connect(client, point, broken_url)
    source_id = created.json()["id"]
    path = f"/sources/{source_id}"
    failed = client.get(path).json()
    assert failed["status"] == "error"
    assert failed["reviews_count"] == 0
    assert failed["last_error"] == "Яндекс Карты вернули HTTP 404"

    duplicate = connect(client, point, CARD_URL)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["details"] == {"source_id": source_id}
    assert client.patch(path, json={"url": "https://example.org"}).status_code == 422
    assert client.patch(f"/sources/{other_point}", json={"url": CARD_URL}).status_code == 404

    def fetch(url, page):
        assert url == CARD_URL
        return make_page([make_review()], number=page, offset=0, pages=1, total=1)

    monkeypatch.setattr(yandex_maps, "fetch_html", fetch)
    response = client.patch(path, json={"url": CARD_URL})
    assert response.status_code == 202
    assert response.json() == {
        **failed,
        "url": CARD_URL,
        "status": "collecting",
        "last_error": None,
    }
    collected = client.get(path).json()
    assert collected["status"] == "ok"
    assert collected["reviews_count"] == 1

    monkeypatch.setattr(yandex_maps, "fetch_html", missing_card)
    assert client.post(f"{path}/collect").status_code == 202
    response = client.patch(path, json={"url": broken_url})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "source_url_conflict"
    assert client.get(path).json()["url"] == CARD_URL
    assert client.get(path).json()["reviews_count"] == 1


def test_concurrent_start_and_expired_worker(sources_api, review_engine, monkeypatch):
    client, own_org, point, _ = sources_api
    started, release = Event(), Event()
    calls = []

    def fetch(*_):
        calls.append(1)
        started.set()
        assert release.wait(5)
        return make_page([make_review()], number=1, offset=0, pages=1, total=1)

    monkeypatch.setattr(yandex_maps, "fetch_html", fetch)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(connect, client, point)
        try:
            assert started.wait(5)
            item = client.get("/sources").json()["items"][0]
            source_id = UUID(item["id"])
            path = f"/sources/{source_id}"
            assert item["status"] == "collecting"
            assert client.get(f"/points/{point}").json()["data_status"] == "collecting"
            assert client.patch(path, json={"url": CARD_URL}).status_code == 409
            assert client.post(f"{path}/collect").status_code == 202
            with review_engine.begin() as db:
                run_id = db.scalar(
                    update(Source)
                    .where(Source.id == source_id)
                    .values(collection_lease_until=datetime.now(UTC) - timedelta(minutes=1))
                    .returning(Source.collection_run_id)
                )
            assert client.get(path).json()["status"] == "error"
            assert client.get("/sources", params={"status": "error"}).json()["total"] == 1
            assert client.get(f"/points/{point}").json()["data_status"] == "error"
            assert client.get("/points").json()["items"][0]["data_status"] == "error"
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 201

    assert calls == [1]
    assert client.get(path).json()["reviews_count"] == 0
    assert client.post(f"{path}/collect").status_code == 202
    run_collection(own_org, source_id, run_id)
    assert calls == [1, 1]
    assert client.get(path).json()["reviews_count"] == 1


def test_source_ownership_csv_and_url_validation(sources_api):
    client, _, point, other_point = sources_api
    assert connect(client, other_point).status_code == 404
    assert connect(client, point, "https://example.org/maps/org/1234").status_code == 422
    assert client.get(f"/sources/{other_point}").status_code == 404
    assert client.post(f"/sources/{other_point}/collect").status_code == 404
    assert client.post(f"/sources/{other_point}/analysis").status_code == 404
    assert client.get("/sources", params={"point_id": other_point}).status_code == 404
    assert client.get("/sources").json()["total"] == 0

    uploaded = client.post(
        "/imports/csv",
        data={"point_id": point},
        files={"file": ("reviews.csv", b"date,text,rating\n2026-12-01,Good,5\n", "text/csv")},
    )
    source_id = uploaded.json()["source_id"]
    item = client.get("/sources").json()["items"][0]
    assert (item["kind"], item["platform"], item["url"], item["reviews_count"]) == (
        "csv",
        None,
        None,
        1,
    )
    assert client.post(f"/sources/{source_id}/collect").status_code == 409
    assert item["analysis"] is None
    response = client.post(f"/sources/{source_id}/analysis")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "analysis_not_supported"
