import json
from datetime import date
from functools import partial
from io import BytesIO
from uuid import UUID, uuid4

import httpx
import pytest
from pypdf import PdfReader
from sqlalchemy.orm import Session

from app.clients import ml
from app.models import Review, ReviewSentiment, Source
from app.seed import DEMO_ORG_ID, OTHER_ORG_ID, POINTS

CSV_POINT, OTHER_POINT, *_ = [p["id"] for p in POINTS if p["organization_id"] == DEMO_ORG_ID]
FOREIGN_POINT = next(p["id"] for p in POINTS if p["organization_id"] == OTHER_ORG_ID)
PERIOD = {"date_from": "2026-11-24", "date_to": "2026-12-13"}


@pytest.fixture
def mock_ml(monkeypatch):
    def install(handler):
        client = partial(httpx.Client, transport=httpx.MockTransport(handler))
        monkeypatch.setattr(ml.httpx, "Client", client)

    return install


def _source(db: Session, point_id: UUID, kind: str = "csv") -> UUID:
    source = Source(point_id=point_id, kind=kind, name="Отзывы")
    db.add(source)
    db.flush()
    return source.id


def _review(
    db: Session, source_id: UUID, day: str, text: str | None, *, review_id: UUID | None = None
) -> UUID:
    review_id = review_id or uuid4()
    db.add(
        Review(
            id=review_id,
            source_id=source_id,
            date=date.fromisoformat(day),
            text=text,
            rating=5,
            dedup_key=str(review_id),
        )
    )
    return review_id


def _ml_response(count: int, quotes: list[dict] | None = None) -> dict:
    praise = []
    if quotes:
        praise.append(
            {"text": "Вкусный кофе", "method": "extractive", "review_count": 1, "quotes": quotes}
        )
    return {
        "status": "ok",
        "reason": None,
        "model_version": "summary-1",
        "text_count": count,
        "excluded_count": 0,
        "small_sample": count < 5,
        "conclusion": "В выборке есть отзывы с текстом.",
        "praise": praise,
        "complaints": [],
    }


def test_summary_uses_dashboard_selection_and_opens_cited_review(review_api, review_db, mock_ml):
    csv_source = _source(review_db, CSV_POINT)
    other_source = _source(review_db, OTHER_POINT)
    same_point_other_source = _source(review_db, CSV_POINT, kind="parser")
    foreign_source = _source(review_db, FOREIGN_POINT)
    foreign_review = _review(review_db, foreign_source, "2026-12-01", "Чужой отзыв")
    _review(review_db, other_source, "2026-12-01", "Другая точка")
    _review(review_db, same_point_other_source, "2026-12-01", "Другой источник точки")
    _review(review_db, csv_source, "2026-11-23", "До начала")
    _review(review_db, csv_source, "2026-12-14", "После конца")
    _review(review_db, csv_source, "2026-12-01", "\u2003\u00a0\r\n")
    _review(review_db, csv_source, "2026-12-01", None)

    quoted_text = "Вкусный  кофе"
    full_text = f"  {quoted_text}! " + "я" * 10_000
    quoted_id = _review(review_db, csv_source, PERIOD["date_from"], full_text)
    unprocessed_id = _review(review_db, csv_source, PERIOD["date_to"], "Без метки")
    review_db.flush()
    review_db.add(ReviewSentiment(review_id=quoted_id, status="done", label="positive", score=1))
    review_db.commit()

    quote = {"review_id": str(quoted_id), "text": quoted_text}

    def handler(request):
        assert request.url.path == "/v1/summary"
        assert json.loads(request.content) == {
            "reviews": [
                {"id": str(unprocessed_id), "text": "Без метки", "label": None},
                {"id": str(quoted_id), "text": full_text[:10_000], "label": "positive"},
            ]
        }
        return httpx.Response(200, json=_ml_response(2, [quote]))

    params = PERIOD | {
        "point_ids": [str(CSV_POINT), str(FOREIGN_POINT)],
        "source_ids": [str(csv_source), str(other_source), str(foreign_source)],
    }
    dashboard = review_api.get("/dashboard", params=params)
    assert dashboard.status_code == 200, dashboard.text

    mock_ml(handler)
    summary = review_api.post("/summary", params=params)
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["filters"] == dashboard.json()["filters"] == params
    assert body["status"] == "ok"
    assert body["total"] == dashboard.json()["kpis"]["reviews_count"] == 4
    assert body["text_count"] == body["excluded_count"] == 2
    assert body["omitted_count"] == 0
    assert body["small_sample"] is True
    assert body["praise"][0]["quotes"] == [quote]

    detail = review_api.get(f"/reviews/{body['praise'][0]['quotes'][0]['review_id']}")
    assert detail.status_code == 200
    review = detail.json()
    assert review["text"] == full_text
    assert review["url"] is None
    assert review["sentiment"] == "positive"
    assert review["source"]["id"] == str(csv_source)
    foreign = review_api.get(f"/reviews/{foreign_review}")
    missing = review_api.get(f"/reviews/{uuid4()}")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()


def test_export_displayed_summary_without_regeneration(review_api, review_db, mock_ml):
    source = _source(review_db, CSV_POINT, kind="parser")
    text = "Вкусный  кофе & чай <без сахара> 👍"
    review_id = _review(review_db, source, PERIOD["date_from"], text)
    review_db.flush()
    url = "https://yandex.ru/maps/org/123/reviews"
    review_db.get(Review, review_id).url = url
    review_db.commit()
    quote = {"review_id": str(review_id), "text": text}
    mock_ml(lambda request: httpx.Response(200, json=_ml_response(1, [quote])))
    params = PERIOD | {"point_ids": [str(CSV_POINT)] * 1001}
    summary = review_api.post("/summary", params=params)
    assert summary.status_code == 200, summary.text
    displayed = summary.json()

    mock_ml(lambda request: pytest.fail("Повторный вызов ML при выгрузке"))
    response = review_api.post("/summary/export.pdf", json=displayed)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == (
        'attachment; filename="reo-summary-2026-11-24_2026-12-13.pdf"'
    )
    assert response.content.startswith(b"%PDF-")
    assert url.encode() in response.content
    pdf = PdfReader(BytesIO(response.content))
    assert text in "\n".join(page.extract_text() for page in pdf.pages)


@pytest.mark.parametrize("with_rating", [False, True])
def test_summary_without_text_responds_without_ml(review_api, review_db, mock_ml, with_rating):
    if with_rating:
        source_id = _source(review_db, CSV_POINT)
        _review(review_db, source_id, PERIOD["date_from"], None)
        review_db.commit()

    def unexpected_request(request):
        pytest.fail(f"Лишний запрос: {request.url.path}")

    mock_ml(unexpected_request)
    response = review_api.post("/summary", params=PERIOD)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "insufficient_data"
    assert body["reason"] == "no_text_reviews"
    assert body["model_version"] is None
    assert body["total"] == body["excluded_count"] == int(with_rating)
    assert body["text_count"] == body["omitted_count"] == 0
    assert body["praise"] == body["complaints"] == []


def test_summary_limit_preserves_totals_and_order(review_api, review_db, mock_ml):
    source_id = _source(review_db, CSV_POINT)
    ids = [UUID(int=i) for i in range(1, 1002)]
    for review_id in reversed(ids):
        _review(review_db, source_id, PERIOD["date_from"], "Кофе", review_id=review_id)
    _review(review_db, source_id, PERIOD["date_to"], None)
    review_db.commit()

    def handler(request):
        reviews = json.loads(request.content)["reviews"]
        assert [review["id"] for review in reviews] == [str(review_id) for review_id in ids[:1000]]
        return httpx.Response(200, json=_ml_response(1000))

    mock_ml(handler)
    response = review_api.post("/summary", params=PERIOD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1002
    assert body["text_count"] == 1000
    assert body["excluded_count"] == body["omitted_count"] == 1


def test_summary_and_review_require_session(client):
    assert client.post("/summary").status_code == 401
    assert client.get(f"/reviews/{uuid4()}").status_code == 401


@pytest.mark.parametrize("unknown_id", [False, True])
def test_ml_summary_rejects_unsupported_quote(mock_ml, unknown_id):
    review_id = str(uuid4())
    other_id = str(uuid4())
    quote_id = str(uuid4()) if unknown_id else other_id
    quote = {"review_id": quote_id, "text": "Вкусный кофе"}
    mock_ml(lambda _: httpx.Response(200, json=_ml_response(2, [quote])))

    with pytest.raises(ml.InvalidSummaryResponseError):
        ml.get_summary(
            "http://ml:8001",
            [
                {"id": review_id, "text": "Вкусный кофе", "label": "positive"},
                {"id": other_id, "text": "Медленно принесли заказ", "label": None},
            ],
        )


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (422, ml.InvalidSummaryResponseError),
        (503, ml.SummaryUnavailableError),
        (504, ml.SummaryTimeoutError),
    ],
)
def test_ml_summary_maps_upstream_errors(mock_ml, status, error):
    mock_ml(lambda _: httpx.Response(status))
    with pytest.raises(error):
        ml.get_summary("http://ml:8001", [{"id": str(uuid4()), "text": "Кофе", "label": None}])
