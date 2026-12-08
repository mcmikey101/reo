from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

ForecastStatus = Literal["ok", "partial", "insufficient_data"]
DashboardForecastError = Literal["ml_unavailable", "forecast_date_out_of_range"]
IndexValue = Annotated[FiniteFloat, Field(ge=0, le=100)]


class ForecastPeriod(BaseModel):
    model_config = ConfigDict(frozen=True)

    period: date
    n: int = Field(ge=0)
    score_sum: FiniteFloat


class ForecastRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    granularity: Literal["week"] = "week"
    horizon: int = Field(default=4, ge=1, le=12)
    interval: Literal[0.8, 0.95] = 0.8
    series: tuple[ForecastPeriod, ...] = Field(min_length=1)


class ForecastHistoryPoint(BaseModel):
    period: date
    n: int = Field(ge=0)
    index: IndexValue | None
    trend: FiniteFloat | None = None
    seasonal: FiniteFloat | None = None


class ForecastTrend(BaseModel):
    available: bool
    direction: Literal["up", "down", "flat"] | None = None
    change_per_period: FiniteFloat | None = None
    reason: str | None = None


class ForecastSeasonality(BaseModel):
    available: bool
    period: int | None = Field(default=None, gt=0)
    reason: str | None = None


class ForecastPoint(BaseModel):
    period: date
    index: IndexValue
    lo: IndexValue
    hi: IndexValue

    @model_validator(mode="after")
    def validate_interval(self) -> "ForecastPoint":
        if not self.lo <= self.index <= self.hi:
            raise ValueError("Границы интервала должны содержать прогнозное значение")
        return self


class ForecastPrediction(BaseModel):
    available: bool
    model: str | None = None
    points: list[ForecastPoint]
    reason: str | None = None


class MlForecast(BaseModel):
    model_version: str = Field(pattern=r"\S")
    status: ForecastStatus
    history: list[ForecastHistoryPoint]
    trend: ForecastTrend
    seasonality: ForecastSeasonality
    forecast: ForecastPrediction


class DashboardForecast(BaseModel):
    status: ForecastStatus | Literal["error"]
    model_version: str | None = None
    reason: DashboardForecastError | None = None
    history: list[ForecastHistoryPoint]
    trend: ForecastTrend
    seasonality: ForecastSeasonality
    prediction: ForecastPrediction
