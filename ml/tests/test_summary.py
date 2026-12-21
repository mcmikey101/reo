"""Контракт POST /v1/summary и дословность цитат."""

import json
import os
from pathlib import Path

import pytest

from sentiment.model import Probabilities
from summary import generator
from summary.model import Quote, _points

FIXTURES = Path(__file__).parent / "fixtures" / "summary"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def post(client, reviews):
    response = client.post("/v1/summary", json={"reviews": reviews})
    assert response.status_code == 200, response.text
    result = response.json()
    sources = {r["id"]: r["text"] for r in reviews}
    for section in ("praise", "complaints"):
        assert len(result[section]) <= 3
        for point in result[section]:
            quotes = point["quotes"]
            assert 1 <= len(quotes) <= min(2, point["review_count"])
            assert len({q["review_id"] for q in quotes}) == len(quotes)
            for quote in quotes:
                assert quote["text"] and quote["text"] in sources[quote["review_id"]]
    return result


def test_contract_and_order(client, monkeypatch):
    def generate(texts):
        assert len(texts) == 2
        assert "кофе" in texts[0] and "ждали" not in texts[0]
        assert "ждали" in texts[1] and "кофе" not in texts[1]
        return ["Хвалят вкусный кофе.", "Заказ долго ждали."]

    monkeypatch.setattr(generator, "generate", generate)
    reviews = fixture("request")["reviews"]
    assert post(client, reviews) == post(client, reviews[::-1]) == fixture("response")


@pytest.mark.parametrize("texts", [[], [None, "", " \n\t "]])
def test_no_text_without_models(client, monkeypatch, texts):
    monkeypatch.setattr("api.main.get_model", lambda _: pytest.fail("Запуск тональности"))
    monkeypatch.setattr(generator, "generate", lambda _: pytest.fail("Запуск ruT5"))
    reviews = [{"id": str(i), "text": text} for i, text in enumerate(texts)]
    assert post(client, reviews) == fixture("empty-response") | {"excluded_count": len(texts)}


def test_mixed_review_and_exact_quotes(client, monkeypatch, stub_sentiment_model):
    def predict(texts):
        assert texts == ["Кофе  вкусный", "заказ\tждали 40 минут!"]
        return [Probabilities(0.9, 0.1, 0), Probabilities(0.1, 0.6, 0.3)]

    monkeypatch.setattr(stub_sentiment_model, "predict", predict)
    monkeypatch.setattr(generator, "generate", lambda _: ["Свободные места", "99% недовольны"])
    review = {"id": "A", "text": "  Кофе  вкусный, но заказ\tждали 40 минут! ", "label": "neutral"}
    result = post(client, [review])
    assert result["small_sample"]
    assert result["praise"][0]["quotes"] == [{"review_id": "A", "text": "Кофе  вкусный"}]
    assert result["complaints"][0]["quotes"][0]["text"] == "заказ\tждали 40 минут!"
    assert result["praise"][0]["method"] == result["complaints"][0]["method"] == "extractive"
    assert "99%" not in result["conclusion"]


def test_missing_weights_and_distinct_reviews(client, monkeypatch, stub_sentiment_model):
    def unavailable(texts):
        raise OSError("Кеш пуст")

    monkeypatch.setattr(generator, "generate", unavailable)
    monkeypatch.setattr(
        stub_sentiment_model, "predict", lambda texts: [Probabilities(0, 0, 1)] * len(texts)
    )
    reviews = [
        {"id": "1", "text": "Сломан терминал! Сломан терминал!"},
        {"id": "2", "text": "Опять сломан терминал."},
        {"id": "3", "text": "Сломан терминал у кассы."},
    ]
    result = post(client, reviews)
    assert result["praise"] == []
    (point,) = result["complaints"]
    assert point["method"] == "extractive"
    assert point["review_count"] == 3
    assert len(point["quotes"]) == 2


def test_neutral_only(client, monkeypatch):
    monkeypatch.setattr(generator, "generate", lambda _: pytest.fail("Нет тем для генерации"))
    result = post(client, [{"id": "n", "text": "Были в четверг", "label": "neutral"}])
    assert result["status"] == "ok" and result["small_sample"]
    assert result["praise"] == result["complaints"] == []


def test_negation_and_unrelated_generation(client, monkeypatch):
    monkeypatch.setattr(generator, "generate", lambda _: ["Заказ доставили", "Есть парковка"])
    result = post(
        client,
        [
            {"id": "1", "text": "Заказ не доставили", "label": "negative"},
            {"id": "2", "text": "Грубый кассир", "label": "negative"},
        ],
    )
    assert [point["text"] for point in result["complaints"]] == [
        "Заказ не доставили",
        "Грубый кассир",
    ]


def test_many_reviews_and_long_text(client, monkeypatch):
    reviews = [
        {"id": str(i), "text": "Хороший сервис " * 600, "label": "positive"} for i in range(300)
    ]

    def generate(texts):
        assert len(texts) == 1 and len(texts[0]) <= 641
        return ["Хороший сервис"]

    monkeypatch.setattr(generator, "generate", generate)
    result = post(client, reviews)
    assert result["praise"][0]["review_count"] == 300
    assert result["complaints"] == []


def test_forged_evidence_is_rejected(monkeypatch):
    monkeypatch.setattr(generator, "generate", lambda _: [""])
    with pytest.raises(ValueError, match="Цитата"):
        _points([[Quote("a", "Хорошо")]], {"a": "Плохо", "b": "Хорошо"})


@pytest.mark.parametrize(
    "reviews",
    [
        [{"id": " ", "text": "Отзыв"}],
        [{"id": "a"}],
        [{"id": "a", "text": "a"}, {"id": "a", "text": "b"}],
        [{"id": "a", "text": "a", "label": "unknown"}],
        [{"id": "a", "text": "x" * 10_001}],
        [{"id": str(i), "text": "a"} for i in range(1001)],
    ],
)
def test_invalid_input(client, reviews):
    response = client.post("/v1/summary", json={"reviews": reviews})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.skipif(os.getenv("REO_TEST_RUT5") != "1", reason="Нужны веса ruT5")
def test_real_model(client):
    result = post(client, fixture("request")["reviews"])
    assert result["praise"] and result["complaints"]
    assert result["model_version"].endswith(generator.VERSION)
