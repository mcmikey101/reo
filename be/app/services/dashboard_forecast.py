import logging
from datetime import date, timedelta
from functools import lru_cache
from time import monotonic
from uuid import UUID

from app.clients import ml
from app.config import get_settings
from app.schemas.dashboard import DashboardWeek
from app.schemas.forecast import (
    DashboardForecast,
    DashboardForecastError,
    ForecastHistoryPoint,
    ForecastPrediction,
    ForecastRequest,
    ForecastSeasonality,
    ForecastTrend,
    MlForecast,
)
from app.schemas.review_selection import ReviewSelection
from app.services.sentiment import satisfaction_index

logger = logging.getLogger(__name__)
FORECAST_CACHE_SECONDS = 300


@lru_cache(maxsize=128)
def _cached_forecast(
    ml_url: str,
    _selection: tuple[UUID, tuple[UUID, ...], tuple[UUID, ...], date, date],
    request: ForecastRequest,
    _cache_window: int,
) -> MlForecast:
    return ml.get_forecast(ml_url, request)


def get_dashboard_forecast(
    organization_id: UUID,
    selection: ReviewSelection,
    weekly: list[DashboardWeek],
    request: ForecastRequest,
) -> DashboardForecast:
    if date.max - request.series[-1].period < timedelta(weeks=request.horizon):
        return _unavailable_forecast(weekly, "forecast_date_out_of_range")

    selection_key = (
        organization_id,
        tuple(sorted(set(selection.point_ids))),
        tuple(sorted(set(selection.source_ids))),
        selection.date_from,
        selection.date_to,
    )
    try:
        forecast = _cached_forecast(
            get_settings().ml_url,
            selection_key,
            request,
            int(monotonic() // FORECAST_CACHE_SECONDS),
        )
    except ml.ForecastError as exc:
        logger.warning("Не удалось получить прогноз для дашборда: %s", exc)
        return _unavailable_forecast(weekly, "ml_unavailable")

    return DashboardForecast(
        status=forecast.status,
        model_version=forecast.model_version,
        history=_visible_history(weekly, {point.period: point for point in forecast.history}),
        trend=forecast.trend,
        seasonality=forecast.seasonality,
        prediction=forecast.forecast,
    )


def _unavailable_forecast(
    weekly: list[DashboardWeek], reason: DashboardForecastError
) -> DashboardForecast:
    return DashboardForecast(
        status="error",
        reason=reason,
        history=_visible_history(weekly, {}),
        trend=ForecastTrend(available=False, reason=reason),
        seasonality=ForecastSeasonality(available=False, reason=reason),
        prediction=ForecastPrediction(available=False, reason=reason, points=[]),
    )


def _visible_history(
    weekly: list[DashboardWeek], forecast_history: dict[date, ForecastHistoryPoint]
) -> list[ForecastHistoryPoint]:
    history = []
    for week in weekly:
        n = week.processed_reviews_count
        forecast = forecast_history.get(week.week_start)
        history.append(
            ForecastHistoryPoint(
                period=week.week_start,
                n=n,
                index=satisfaction_index(week.score_sum / n if n else None),
                trend=forecast.trend if forecast else None,
                seasonal=forecast.seasonal if forecast else None,
            )
        )
    return history
