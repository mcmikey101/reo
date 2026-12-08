"""Недельный и дневной прогноз индекса по агрегатам бэкенда."""

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from statistics import NormalDist
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator, model_validator

from tsa.model import MODEL_VERSION, Observation, fit

router = APIRouter()
Granularity = Literal["week", "day"]
Reason = Literal["too_sparse", "history_too_short"]


@dataclass(frozen=True)
class SeriesRules:
    step: timedelta
    season: int
    min_trend: int
    min_forecast: int
    min_seasonal: int


RULES = {
    "week": SeriesRules(
        timedelta(weeks=1), season=52, min_trend=8, min_forecast=12, min_seasonal=104
    ),
    "day": SeriesRules(timedelta(days=1), season=7, min_trend=28, min_forecast=42, min_seasonal=56),
}


class PeriodAggregate(BaseModel):
    period: date
    n: int = Field(strict=True, ge=0, le=2**63 - 1)
    score_sum: float = Field(strict=True, allow_inf_nan=False)

    @field_validator("period", mode="before")
    @classmethod
    def calendar_date(cls, value: object) -> object:
        if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
            raise ValueError("Ожидается дата в формате YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def valid_score_sum(self) -> "PeriodAggregate":
        if abs(self.score_sum) > self.n:
            raise ValueError("Сумма score должна быть в пределах от −n до n")
        return self

    @property
    def index(self) -> float | None:
        return 50 * (1 + self.score_sum / self.n) if self.n else None


class ForecastRequest(BaseModel):
    granularity: Granularity
    horizon: int = Field(default=4, strict=True, ge=1, le=12)
    interval: Literal[0.8, 0.95] = 0.8
    series: list[PeriodAggregate]

    @model_validator(mode="after")
    def regular_periods(self) -> "ForecastRequest":
        if not self.series:
            return self
        if self.granularity == "week" and self.series[0].period.weekday() != 0:
            raise ValueError("Недельный ряд должен начинаться в понедельник")
        step = RULES[self.granularity].step
        for previous, current in pairwise(self.series):
            if current.period - previous.period != step:
                raise ValueError("Периоды должны идти подряд по возрастанию дат")
        if date.max - self.series[-1].period < self.horizon * step:
            raise ValueError("Горизонт выходит за диапазон календарных дат")
        return self


class HistoryPoint(BaseModel):
    period: date
    n: int
    index: float | None
    trend: float | None
    seasonal: float | None


class Component(BaseModel):
    available: bool
    reason: Reason | None


class Trend(Component):
    direction: Literal["up", "down", "flat"] | None = None
    change_per_period: float | None = None


class Seasonality(Component):
    period: int | None


class ForecastPoint(BaseModel):
    period: date
    index: float
    lo: float
    hi: float


class Forecast(Component):
    model: str | None = None
    points: list[ForecastPoint] = Field(default_factory=list)


class ForecastResponse(BaseModel):
    model_version: str = MODEL_VERSION
    status: Literal["ok", "partial", "insufficient_data"]
    history: list[HistoryPoint]
    trend: Trend
    seasonality: Seasonality
    forecast: Forecast


def bounded_index(value: float) -> float:
    return round(min(100.0, max(0.0, value)), 1)


@router.post("/v1/forecast")
def forecast(body: ForecastRequest) -> ForecastResponse:
    rules = RULES[body.granularity]
    history = []
    observations = []
    for t, point in enumerate(body.series):
        index = point.index
        if index is not None:
            observations.append(Observation(t, index, point.n))
        history.append(
            HistoryPoint(
                period=point.period,
                n=point.n,
                index=round(index, 1) if index is not None else None,
                trend=None,
                seasonal=None,
            )
        )

    def unavailable(minimum: int) -> Reason | None:
        if 2 * len(observations) < len(history):
            return "too_sparse"
        if len(observations) < minimum:
            return "history_too_short"
        return None

    trend_reason = unavailable(rules.min_trend)
    forecast_reason = unavailable(rules.min_forecast)
    seasonal_reason = unavailable(rules.min_seasonal)
    if seasonal_reason is None:
        counts = Counter(p.t % rules.season for p in observations)
        if any(counts[phase] < 2 for phase in range(rules.season)):
            seasonal_reason = "too_sparse"

    period = rules.season if seasonal_reason is None else None
    response = ForecastResponse(
        status="insufficient_data",
        history=history,
        trend=Trend(available=trend_reason is None, reason=trend_reason),
        seasonality=Seasonality(
            available=period is not None, reason=seasonal_reason, period=period
        ),
        forecast=Forecast(available=forecast_reason is None, reason=forecast_reason),
    )
    if trend_reason is not None:
        return response

    model = fit(observations, period or 1)
    change = round(model.slope, 4)
    response.trend.change_per_period = change
    response.trend.direction = "up" if change > 0 else "down" if change < 0 else "flat"
    response.status = "ok" if period is not None else "partial"
    for t, point in enumerate(response.history):
        point.trend = bounded_index(model.trend(t))
        if period is not None:
            point.seasonal = round(model.seasonal[t % period], 1)

    if forecast_reason is None:
        response.forecast.model = "weighted_linear_seasonal" if period else "weighted_linear"
        quantile = NormalDist().inv_cdf((1 + body.interval) / 2)
        for h in range(1, body.horizon + 1):
            index, lo, hi = model.predict(len(history) - 1 + h, quantile)
            response.forecast.points.append(
                ForecastPoint(
                    period=history[-1].period + h * rules.step,
                    index=bounded_index(index),
                    lo=bounded_index(lo),
                    hi=bounded_index(hi),
                )
            )
    return response
