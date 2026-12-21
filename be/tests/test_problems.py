import json
from datetime import date
from functools import partial
from uuid import uuid4

import httpx
import pytest

from app.clients import ml
from app.models import Review, ReviewSentiment, Source
from app.schemas.problems import PROBLEMS_REVIEW_LIMIT
from app.seed import DEMO_ORG_ID, OTHER_ORG_ID, POINTS

POINT, OTHER_POINT, *_ = [p["id"] for p in POINTS if p["organization_id"] == DEMO_ORG_ID]
FOREIGN_POINT = next(p["id"] for p in POINTS if p["organization_id"] == OTHER_ORG_ID)
PERIOD = {"date_from": "2026-11-24", "date_to": "2026-12-13"}
URL = "/dashboard/problems"
REVIEWS_URL = f"{URL}/reviews"


@pytest.fixture
def mock_ml(monkeypatch):
    def install(handler):
        monkeypatch.setattr(
            ml.httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(handler))
        )

    return install


def _source(db, point_id=POINT, *, kind="csv"):
    source = Source(point_id=point_id, kind=kind, name="Отзывы")
    db.add(source)
    db.flush()
    return source.id


def _review(db, source_id, text, day="2026-12-01", *, label="negative", status="done"):
    review_id = uuid4()
    db.add(
        Review(
            id=review_id,
            source_id=source_id,
            date=date.fromisoformat(day),
            text=text,
            rating=1,
            dedup_key=str(review_id),
        )
    )
    if status is not None:
        db.flush()
        db.add(ReviewSentiment(review_id=review_id, status=status, label=label, score=-1))
    return str(review_id)


def _ml_response(groups, ungrouped):
    return {
        "status": "ok" if groups else "insufficient_data",
        "reason": None if groups else "no_similar_reviews",
        "model_version": "problems-1",
        "embedding_version": "test-1",
        "groups": groups,
        "ungrouped_review_ids": ungrouped,
    }


def _unexpected_ml(request):
    pytest.fail(f"Лишний запрос к ML: {request.url.path}")


def test_groups_follow_dashboard_selection_and_open_only_member_reviews(
    review_api, review_db, mock_ml
):
    source = _source(review_db)
    foreign_source = _source(review_db, FOREIGN_POINT)
    foreign_id = _review(review_db, foreign_source, "Чужой отзыв")
    other_point_source = _source(review_db, OTHER_POINT)
    wrong_point = _review(review_db, other_point_source, "Другая точка")
    wrong_source = _review(review_db, _source(review_db, kind="parser"), "Другой источник")
    wrong_date = _review(review_db, source, "До выборки", "2026-11-23")
    _review(review_db, source, "После выборки", "2026-12-14")
    _review(review_db, source, None)
    _review(review_db, source, "\u2003\r\n\xa0")
    _review(review_db, source, " " * 10_000 + "Текст за пределом лимита")
    _review(review_db, source, "Понравилось", label="positive")
    _review(review_db, source, "Нейтральный", label="neutral")
    _review(review_db, source, "Анализ завершился ошибкой", status="error", label=None)
    _review(review_db, source, "Анализ ещё не запущен", status=None)

    long_text = "Очень долго ждали заказ. " + "ж" * 10_000
    first = _review(review_db, source, long_text, PERIOD["date_from"])
    last = _review(review_db, source, "Долго ждали заказ", PERIOD["date_to"])
    table_one = _review(review_db, source, "Грязные столы")
    table_two = _review(review_db, source, "Столы были грязные", "2026-12-02")
    ungrouped = _review(review_db, source, "Кофе был холодным")
    review_db.commit()

    ml_groups = [
        {"name": "Долго ждали заказ", "review_ids": [first, last]},
        {"name": "Грязные столы", "review_ids": [table_one, table_two]},
    ]

    def handler(request):
        assert request.url.path == "/v1/problems"
        sent = json.loads(request.content)["reviews"]
        expected = {
            first: long_text[:10_000],
            last: "Долго ждали заказ",
            table_one: "Грязные столы",
            table_two: "Столы были грязные",
            ungrouped: "Кофе был холодным",
        }
        assert sent == [
            {"id": review_id, "text": expected[review_id]} for review_id in sorted(expected)
        ]
        return httpx.Response(200, json=_ml_response(ml_groups, [ungrouped]))

    params = PERIOD | {
        "point_ids": [str(POINT), str(FOREIGN_POINT)],
        "source_ids": [str(source), str(foreign_source), str(other_point_source)],
    }
    dashboard = review_api.get("/dashboard", params=params)
    assert dashboard.status_code == 200, dashboard.text
    mock_ml(handler)
    response = review_api.post(URL, params=params)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filters"] == dashboard.json()["filters"] == params
    assert body["total"] == dashboard.json()["kpis"]["reviews_count"] == 12
    assert body["eligible_count"] == 5
    assert body["status"] == "ok"
    assert body["reason"] is body["message"] is None
    first_group, second_group = body["groups"]
    assert first_group == ml_groups[0] | {
        "review_count": 2,
        "share_pct": 100 * 2 / 12,
        "weekly": [
            {"week_start": "2026-11-23", "review_count": 1},
            {"week_start": "2026-12-07", "review_count": 1},
        ],
    }
    assert second_group["weekly"] == [{"week_start": "2026-11-30", "review_count": 2}]

    mock_ml(_unexpected_ml)
    drilldown = body["filters"] | {"review_ids": first_group["review_ids"], "limit": 1}
    page_one = review_api.post(REVIEWS_URL, json=drilldown)
    page_two = review_api.post(REVIEWS_URL, json=drilldown | {"offset": 1})
    assert page_one.status_code == page_two.status_code == 200
    assert page_one.json()["total"] == page_two.json()["total"] == 2
    assert [item["id"] for item in page_one.json()["items"]] == [last]
    assert [item["id"] for item in page_two.json()["items"]] == [first]
    assert page_two.json()["items"][0]["text"] == long_text

    outside = [foreign_id, wrong_point, wrong_source, wrong_date, str(uuid4())]
    filtered = review_api.post(REVIEWS_URL, json=drilldown | {"review_ids": outside})
    assert filtered.json() == {"items": [], "total": 0, "limit": 1, "offset": 0}


@pytest.mark.parametrize(
    ("eligible", "extra_review", "status", "reason"),
    [
        (0, False, "insufficient_data", "empty_selection"),
        (0, True, "insufficient_data", "too_few_reviews"),
        (1, False, "insufficient_data", "too_few_reviews"),
        (PROBLEMS_REVIEW_LIMIT + 1, True, "limit_exceeded", "too_many_reviews"),
    ],
)
def test_problem_selection_errors_do_not_call_ml(
    review_api, review_db, mock_ml, eligible, extra_review, status, reason
):
    source = _source(review_db)
    for _ in range(eligible):
        _review(review_db, source, "Жалоба с текстом")
    if extra_review:
        _review(review_db, source, None)
    review_db.commit()
    mock_ml(_unexpected_ml)

    response = review_api.post(URL, params=PERIOD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == status
    assert body["reason"] == reason
    assert body["message"]
    assert body["total"] == eligible + extra_review
    assert body["eligible_count"] == eligible
    assert body["model_version"] is None
    assert body["groups"] == []


def test_problems_without_similar_reviews(review_api, review_db, mock_ml):
    source = _source(review_db)
    ids = [_review(review_db, source, text) for text in ("Шумный зал", "Дорогой кофе")]
    review_db.commit()
    mock_ml(lambda _: httpx.Response(200, json=_ml_response([], ids)))

    response = review_api.post(URL, params=PERIOD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "insufficient_data"
    assert body["reason"] == "no_similar_reviews"
    assert body["message"]
    assert body["model_version"] == "problems-1"
    assert body["groups"] == []


@pytest.mark.parametrize("case", ["unknown", "duplicate", "missing", "inconsistent_state"])
def test_ml_problems_rejects_inconsistent_membership(mock_ml, case):
    first, second = str(uuid4()), str(uuid4())
    groups = [{"name": "Долгое ожидание", "review_ids": [first, second]}]
    ungrouped = []
    if case == "unknown":
        groups[0]["review_ids"] = [first, str(uuid4())]
    if case == "duplicate":
        ungrouped = [first]
    if case == "missing":
        groups = []
        ungrouped = [first]
    payload = _ml_response(groups, ungrouped)
    if case == "inconsistent_state":
        payload.update(status="insufficient_data", reason="no_similar_reviews")
    mock_ml(lambda _: httpx.Response(200, json=payload))

    with pytest.raises(ml.InvalidProblemsResponseError):
        ml.get_problems(
            "http://ml:8001",
            [{"id": first, "text": "Ждали долго"}, {"id": second, "text": "Долго не несли"}],
        )


@pytest.mark.parametrize(
    ("upstream", "status", "code"),
    [(422, 502, "ml_invalid_response"), (503, 503, "ml_unavailable"), (504, 504, "ml_timeout")],
)
def test_problem_upstream_errors_use_api_error_contract(
    review_api, review_db, mock_ml, upstream, status, code
):
    source = _source(review_db)
    _review(review_db, source, "Ждали долго")
    _review(review_db, source, "Долго не несли")
    review_db.commit()
    mock_ml(lambda _: httpx.Response(upstream))

    response = review_api.post(URL, params=PERIOD)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_problem_routes_require_session(client):
    assert client.post(URL).status_code == 401
    assert client.post(REVIEWS_URL, json={"review_ids": [str(uuid4())]}).status_code == 401


@pytest.mark.parametrize("ids", [[], ["bad-id"], [str(uuid4())] * (PROBLEMS_REVIEW_LIMIT + 1)])
def test_problem_reviews_validate_member_ids(review_api, ids):
    assert review_api.post(REVIEWS_URL, json={"review_ids": ids}).status_code == 422
