"""Контракт отбора и группировки отрицательных текстовых отзывов (REO-55)."""

import logging
from math import hypot
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator, model_validator

from problems import encoder
from problems.model import MODEL_VERSION, Complaint, Group, cluster

router = APIRouter()
logger = logging.getLogger("reo_ml")
MAX_REVIEWS = 1000


class Embedding(BaseModel):
    model_config = ConfigDict(strict=True)

    version: str = Field(pattern=r"\S")
    vector: list[FiniteFloat] = Field(min_length=encoder.DIMENSION, max_length=encoder.DIMENSION)

    @field_validator("vector")
    @classmethod
    def normalized(cls, vector: list[float]) -> list[float]:
        if abs(hypot(*vector) - 1) > 0.001:
            raise ValueError("Ожидается единичный вектор")
        return vector


class NegativeReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=r"\S")
    text: str = Field(pattern=r"\S", max_length=10_000)
    label: Literal["negative"] = "negative"
    embedding: Embedding | None = None


class ProblemsRequest(BaseModel):
    reviews: list[NegativeReview] = Field(max_length=MAX_REVIEWS)

    @model_validator(mode="after")
    def unique_ids(self) -> "ProblemsRequest":
        if len({item.id for item in self.reviews}) != len(self.reviews):
            raise ValueError("id отзывов должны быть уникальны")
        return self


class ProblemsResponse(BaseModel):
    model_version: str = MODEL_VERSION
    embedding_version: str = encoder.VERSION
    status: Literal["ok", "insufficient_data"]
    reason: Literal["too_few_reviews", "no_similar_reviews"] | None = None
    groups: list[Group]
    ungrouped_review_ids: list[str]


def embeddings(texts: list[str]) -> list[Embedding]:
    return [Embedding(version=encoder.VERSION, vector=v) for v in encoder.encode(texts)]


@router.post("/v1/problems")
def problems(body: ProblemsRequest) -> ProblemsResponse:
    reviews = sorted(body.reviews, key=lambda review: review.id)
    if len(reviews) < 2:
        return ProblemsResponse(
            status="insufficient_data",
            reason="too_few_reviews",
            groups=[],
            ungrouped_review_ids=[review.id for review in reviews],
        )

    vectors = {
        review.id: review.embedding.vector
        for review in reviews
        if review.embedding and review.embedding.version == encoder.VERSION
    }
    missing = [review for review in reviews if review.id not in vectors]
    if missing:
        try:
            calculated = embeddings([review.text for review in missing])
        except Exception as exc:
            logger.exception("Не удалось вычислить векторы жалоб")
            raise HTTPException(503, "Модель эмбеддингов недоступна") from exc
        for review, result in zip(missing, calculated, strict=True):
            vectors[review.id] = result.vector

    groups, ungrouped = cluster([Complaint(r.id, r.text, vectors[r.id]) for r in reviews])
    return ProblemsResponse(
        status="ok" if groups else "insufficient_data",
        reason=None if groups else "no_similar_reviews",
        groups=groups,
        ungrouped_review_ids=ungrouped,
    )
