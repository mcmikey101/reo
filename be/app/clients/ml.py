"""HTTP-клиент ML-сервиса. Контракт — docs/ml-contract.md."""

from dataclasses import dataclass
from time import sleep
from typing import Annotated, Literal, TypedDict
from uuid import UUID

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.errors import AppError
from app.schemas.forecast import ForecastRequest, MlForecast
from app.schemas.health import MlStatus
from app.schemas.summary import SummaryResult

FORECAST_TIMEOUT = httpx.Timeout(2.0, connect=1.0)

# ML пакует тексты по длине самого длинного, поэтому для CPU берём запас от лимита 256.
SENTIMENT_BATCH_SIZE = 32
SENTIMENT_PADDED_TEXT_BUDGET = 8_192
SENTIMENT_TEXT_LIMIT = 10_000
SENTIMENT_TIMEOUT = httpx.Timeout(60, connect=5)
SENTIMENT_SINGLE_TIMEOUT = httpx.Timeout(60, connect=5, read=120)
RETRY_DELAYS = (1, 4, 16)

SUMMARY_REVIEW_LIMIT = 1_000
SUMMARY_TEXT_LIMIT = 10_000
SUMMARY_TIMEOUT = httpx.Timeout(120, connect=5)

PROBLEMS_TIMEOUT = httpx.Timeout(120, connect=5)


@dataclass(frozen=True)
class SentimentReview:
    id: UUID
    text: str | None
    rating: float | None


Probability = Annotated[float, Field(ge=0, le=1)]


class Probabilities(BaseModel):
    pos: Probability
    neu: Probability
    neg: Probability


class SentimentDone(BaseModel):
    id: str
    status: Literal["ok"]
    reason: None
    method: Literal["model", "rating"]
    label: Literal["positive", "neutral", "negative"]
    probs: Probabilities
    score: Annotated[float, Field(ge=-1, le=1)]


class SentimentSkipped(BaseModel):
    id: str
    status: Literal["skipped"]
    reason: Literal["no_text_no_rating", "invalid_rating"]
    method: None
    label: None
    probs: None
    score: None


class SentimentResponse(BaseModel):
    model_version: str = Field(min_length=1, pattern=r"\S")
    results: list[Annotated[SentimentDone | SentimentSkipped, Field(discriminator="status")]]


class SentimentError(Exception):
    def __init__(self, code: str, *, retryable: bool = False, split_batch: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.split_batch = split_batch


class ForecastError(Exception):
    """ML не вернул прогноз, соответствующий запросу и контракту."""


class SummaryReview(TypedDict):
    id: str
    text: str
    label: str | None


class MlSummary(SummaryResult):
    status: Literal["ok"]
    reason: None
    model_version: str = Field(pattern=r"\S")


class SummaryUnavailableError(AppError):
    status_code = 503
    code = "ml_unavailable"
    message = "Сервис суммаризации временно недоступен. Повторите позже"


class SummaryTimeoutError(AppError):
    status_code = 504
    code = "ml_timeout"
    message = "Сервис суммаризации не успел ответить. Повторите позже"


class InvalidSummaryResponseError(AppError):
    status_code = 502
    code = "ml_invalid_response"
    message = "Не удалось получить сводку от сервиса суммаризации. Повторите позже"


def get_summary(base_url: str, reviews: list[SummaryReview]) -> MlSummary:
    try:
        with httpx.Client(base_url=base_url, timeout=SUMMARY_TIMEOUT, trust_env=False) as client:
            response = client.post("/v1/summary", json={"reviews": reviews})
    except httpx.TimeoutException as exc:
        raise SummaryTimeoutError() from exc
    except (httpx.RequestError, httpx.InvalidURL) as exc:
        raise SummaryUnavailableError() from exc

    if response.status_code == 503:
        raise SummaryUnavailableError()
    if response.status_code == 504:
        raise SummaryTimeoutError()
    if response.status_code != 200:
        raise InvalidSummaryResponseError()
    try:
        summary = MlSummary.model_validate_json(response.content, strict=True)
    except ValidationError as exc:
        raise InvalidSummaryResponseError() from exc

    if (
        summary.text_count != len(reviews)
        or summary.excluded_count != 0
        or summary.small_sample != (len(reviews) < 5)
    ):
        raise InvalidSummaryResponseError()

    texts = {review["id"]: review["text"] for review in reviews}
    for point in summary.praise + summary.complaints:
        quote_ids = {quote.review_id for quote in point.quotes}
        if len(quote_ids) != len(point.quotes) or not (
            len(quote_ids) <= point.review_count <= len(texts)
        ):
            raise InvalidSummaryResponseError()
        for quote in point.quotes:
            if quote.text not in texts.get(str(quote.review_id), ""):
                raise InvalidSummaryResponseError()
    return summary


class ProblemsReview(TypedDict):
    id: str
    text: str


class MlProblemGroup(BaseModel):
    name: str = Field(pattern=r"\S", max_length=100)
    review_ids: list[str] = Field(min_length=2)


class MlProblems(BaseModel):
    model_version: str = Field(pattern=r"\S")
    embedding_version: str = Field(pattern=r"\S")
    status: Literal["ok", "insufficient_data"]
    reason: Literal["too_few_reviews", "no_similar_reviews"] | None
    groups: list[MlProblemGroup]
    ungrouped_review_ids: list[str]


class ProblemsUnavailableError(AppError):
    status_code = 503
    code = "ml_unavailable"
    message = "Сервис группировки жалоб временно недоступен. Повторите позже"


class ProblemsTimeoutError(AppError):
    status_code = 504
    code = "ml_timeout"
    message = "Сервис группировки жалоб не успел ответить. Повторите позже"


class InvalidProblemsResponseError(AppError):
    status_code = 502
    code = "ml_invalid_response"
    message = "Не удалось получить группы жалоб. Повторите позже"


def get_problems(base_url: str, reviews: list[ProblemsReview]) -> MlProblems:
    try:
        with httpx.Client(base_url=base_url, timeout=PROBLEMS_TIMEOUT, trust_env=False) as client:
            response = client.post("/v1/problems", json={"reviews": reviews})
    except httpx.TimeoutException as exc:
        raise ProblemsTimeoutError() from exc
    except (httpx.RequestError, httpx.InvalidURL) as exc:
        raise ProblemsUnavailableError() from exc

    if response.status_code == 503:
        raise ProblemsUnavailableError()
    if response.status_code == 504:
        raise ProblemsTimeoutError()
    if response.status_code != 200:
        raise InvalidProblemsResponseError()
    try:
        result = MlProblems.model_validate_json(response.content, strict=True)
    except ValidationError as exc:
        raise InvalidProblemsResponseError() from exc

    expected_ids = {review["id"] for review in reviews}
    result_ids = result.ungrouped_review_ids + [
        review_id for group in result.groups for review_id in group.review_ids
    ]
    if set(result_ids) != expected_ids or len(result_ids) != len(expected_ids):
        raise InvalidProblemsResponseError()

    if result.groups:
        expected_state = ("ok", None)
    else:
        reason = "too_few_reviews" if len(reviews) < 2 else "no_similar_reviews"
        expected_state = ("insufficient_data", reason)
    if (result.status, result.reason) != expected_state:
        raise InvalidProblemsResponseError()
    return result


def get_forecast(base_url: str, request: ForecastRequest) -> MlForecast:
    try:
        with httpx.Client(base_url=base_url, timeout=FORECAST_TIMEOUT, trust_env=False) as client:
            response = client.post("/v1/forecast", json=request.model_dump(mode="json"))
        if response.status_code != 200:
            raise ForecastError(f"ML ответил HTTP {response.status_code}")
        forecast = MlForecast.model_validate_json(response.content, strict=True)
    except (httpx.HTTPError, httpx.InvalidURL, ValidationError) as exc:
        raise ForecastError(type(exc).__name__) from exc

    expected_history = [(week.period, week.n) for week in request.series]
    if [(week.period, week.n) for week in forecast.history] != expected_history:
        raise ForecastError("История прогноза не соответствует запросу")

    points = forecast.forecast.points
    expected_count = request.horizon if forecast.forecast.available else 0
    last_week = request.series[-1].period.toordinal()
    if len(points) != expected_count or any(
        point.period.toordinal() != last_week + 7 * i for i, point in enumerate(points, 1)
    ):
        raise ForecastError("Прогнозные недели не соответствуют запросу")
    return forecast


def get_sentiment(client: httpx.Client, reviews: list[SentimentReview]) -> SentimentResponse:
    """Отправить пачку и проверить, что ML ответил ровно по переданным отзывам."""
    payload: list[dict[str, str | float | None]] = [
        {"id": str(review.id), "text": review.text, "rating": review.rating} for review in reviews
    ]
    for delay in RETRY_DELAYS:
        try:
            response = _post_sentiment(client, payload)
        except SentimentError as exc:
            if not exc.retryable:
                raise
            sleep(delay)
        else:
            break
    else:
        response = _post_sentiment(client, payload)

    expected_ids = {str(review.id) for review in reviews}
    result_ids = {result.id for result in response.results}
    if len(response.results) != len(reviews) or result_ids != expected_ids:
        raise SentimentError("ml_invalid_response")
    return response


def _post_sentiment(
    client: httpx.Client, payload: list[dict[str, str | float | None]]
) -> SentimentResponse:
    can_split = len(payload) > 1
    timeout = client.timeout if can_split else SENTIMENT_SINGLE_TIMEOUT
    try:
        response = client.post("/v1/sentiment", json={"reviews": payload}, timeout=timeout)
    except httpx.ReadTimeout as exc:
        raise SentimentError("ml_timeout", retryable=not can_split, split_batch=can_split) from exc
    except httpx.TimeoutException as exc:
        raise SentimentError("ml_timeout", retryable=True) from exc
    except httpx.RequestError as exc:
        raise SentimentError("ml_unavailable") from exc

    if response.status_code != 200:
        if can_split and response.status_code in (413, 504):
            raise SentimentError(f"ml_http_{response.status_code}", split_batch=True)
        raise SentimentError(f"ml_http_{response.status_code}", retryable=response.is_server_error)
    try:
        return SentimentResponse.model_validate_json(response.content, strict=True)
    except ValidationError as exc:
        raise SentimentError("ml_invalid_response") from exc


async def get_health(base_url: str, timeout: float) -> MlStatus:
    """Проверить готовность модели, включая штатную загрузку весов."""
    # ML — внутренний сервис: прокси из HTTP(S)_PROXY к нему не применяем
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        response = await client.get(f"{base_url}/v1/health")
    if response.status_code not in (200, 503):
        return "error"
    body = response.json()
    status = body.get("status") if isinstance(body, dict) else None
    if response.status_code == 200 and status == "ok":
        return "ok"
    if response.status_code == 503 and status == "loading":
        return "loading"
    return "error"
