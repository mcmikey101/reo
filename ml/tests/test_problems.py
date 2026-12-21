"""Проверки группировки по текстам и по сохранённым векторам."""

import json
import os
import re
from math import sqrt
from pathlib import Path
from types import SimpleNamespace

import pytest

from problems import encoder
from sentiment.model import Probabilities

FIXTURES = Path(__file__).parent / "fixtures" / "problems"


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def word_vectors(texts):
    """Автономный контроль без весов. Признаки строятся из слов без знания тем и id."""
    documents = [set(re.findall(r"\w+", text.lower())) for text in texts]
    vocab = sorted(set.union(*documents))
    return [
        [int(word in doc) / sqrt(len(doc)) for word in vocab]
        + [0.0] * (encoder.DIMENSION - len(vocab))
        for doc in documents
    ]


def embedding(axis=0):
    vector = [0.0] * encoder.DIMENSION
    vector[axis] = 1.0
    return {"version": encoder.VERSION, "vector": vector}


def post(client, reviews):
    response = client.post("/v1/problems", json={"reviews": reviews})
    assert response.status_code == 200, response.text
    return response.json()


def test_control_by_source_text_and_permutation(client, monkeypatch):
    monkeypatch.setattr(encoder, "encode", word_vectors)
    reviews = fixture("request")["reviews"]
    assert post(client, reviews) == post(client, reviews[::-1]) == fixture("response")


@pytest.mark.skipif(os.getenv("REO_TEST_RUBERT") != "1", reason="Нужны веса rubert-tiny2")
def test_control_with_real_encoder(client):
    assert post(client, fixture("request")["reviews"]) == fixture("response")


@pytest.mark.parametrize("reviews", [[], [{"id": "a", "text": "Нет сдачи"}]])
def test_too_few_reviews_without_model(client, reviews):
    result = post(client, reviews)
    assert result["status"] == "insufficient_data"
    assert result["reason"] == "too_few_reviews"
    assert result["groups"] == []
    assert result["ungrouped_review_ids"] == [r["id"] for r in reviews]


def test_cached_vectors_and_paraphrases(client, monkeypatch):
    monkeypatch.setattr(encoder, "encode", lambda _: pytest.fail("Повторный инференс"))
    reviews = [
        {"id": "a", "text": "Хамство продавца", "embedding": embedding()},
        {"id": "b", "text": "Грубый кассир", "embedding": embedding(1)},
    ]
    report = post(client, reviews)
    assert report["status"] == "insufficient_data"
    assert report["reason"] == "no_similar_reviews"
    assert report["ungrouped_review_ids"] == ["a", "b"]
    assert report["groups"] == []

    reviews[1]["embedding"] = embedding()
    report = post(client, reviews)
    assert report["groups"] == [{"name": "Хамство продавца", "review_ids": ["a", "b"]}]
    assert report["ungrouped_review_ids"] == []


def test_recompute_only_stale_and_missing(client, monkeypatch):
    def encode(texts):
        assert texts == ["Плохая связь", "Нет сигнала"]
        return [embedding()["vector"], embedding()["vector"]]

    monkeypatch.setattr(encoder, "encode", encode)
    reviews = [
        {"id": "a", "text": "Нет сети", "embedding": embedding()},
        {"id": "b", "text": "Плохая связь", "embedding": embedding(1) | {"version": "old"}},
        {"id": "c", "text": "Нет сигнала"},
    ]
    assert post(client, reviews)["groups"][0]["review_ids"] == ["a", "b", "c"]


@pytest.mark.parametrize(
    "change",
    [
        {"id": " "},
        {"text": "  "},
        {"label": "positive"},
        {"id": "a"},
        {"embedding": {"version": "x", "vector": [1.0]}},
        {"embedding": {"version": "x", "vector": [0.0] * encoder.DIMENSION}},
    ],
)
def test_invalid_input(client, change):
    reviews = [{"id": "a", "text": "Грязно"}, {"id": "b", "text": "Шумно"} | change]
    response = client.post("/v1/problems", json={"reviews": reviews})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize("available", [True, False])
def test_only_negative_text_is_encoded(client, stub_sentiment_model, monkeypatch, available):
    def encode(texts):
        assert texts == ["Хамят"]
        if not available:
            raise OSError("Нет весов")
        return [embedding()["vector"]]

    monkeypatch.setattr(encoder, "encode", encode)
    monkeypatch.setattr(
        stub_sentiment_model,
        "predict",
        lambda _: [Probabilities(0.1, 0.6, 0.3), Probabilities(1, 0, 0)],
    )
    reviews = [
        {"id": "a", "text": "Хамят", "rating": None},
        {"id": "b", "text": "Спасибо", "rating": None},
        {"id": "c", "text": None, "rating": 1},
    ]
    response = client.post("/v1/sentiment", json={"reviews": reviews})
    assert response.status_code == 200
    a, b, c = response.json()["results"]
    assert a["label"] == c["label"] == "negative"
    assert a.get("embedding") == (embedding() if available else None)
    assert "embedding" not in b and "embedding" not in c


def test_encoder_failure_is_not_insufficient_data(client, monkeypatch):
    def offline(_):
        raise OSError("Нет весов")

    monkeypatch.setattr(encoder, "encode", offline)
    response = client.post("/v1/problems", json=fixture("request"))
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_not_ready"


def test_reject_oversized_selection(client):
    reviews = [{"id": str(i), "text": "Очередь"} for i in range(1001)]
    response = client.post("/v1/problems", json={"reviews": reviews})
    assert response.status_code == 422


def test_encoder_batches_and_normalizes_cls(monkeypatch):
    import torch

    batches = []

    def tokenize(texts, **options):
        assert options["max_length"] == 512
        batches.append(len(texts))
        return {"count": len(texts)}

    def model(count):
        assert not torch.is_grad_enabled()
        hidden = torch.zeros(count, 2, encoder.DIMENSION)
        hidden[:, 0, 0] = 5
        hidden[:, 1, 1] = 1
        return SimpleNamespace(last_hidden_state=hidden)

    monkeypatch.setattr(encoder, "_load", lambda: (tokenize, model))
    vectors = encoder.encode(["Задержали доставку"] * (encoder.BATCH_SIZE + 1))
    assert batches == [encoder.BATCH_SIZE, 1]
    assert vectors == [embedding()["vector"]] * (encoder.BATCH_SIZE + 1)
