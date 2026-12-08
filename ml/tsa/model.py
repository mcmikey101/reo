"""Взвешенный линейный тренд с аддитивной поправкой для каждой фазы сезона."""

from dataclasses import dataclass
from math import fsum, sqrt
from statistics import mean

MODEL_VERSION = "fc-0.1"


@dataclass(frozen=True)
class Observation:
    t: int
    index: float
    n: int


@dataclass(frozen=True)
class LinearForecast:
    intercept: float
    slope: float
    seasonal: list[float]
    phase_centers: list[float]
    phase_weights: list[int]
    time_ss: float
    residual_variance: float
    mean_weight: float

    def trend(self, t: int) -> float:
        return self.intercept + self.slope * t

    def predict(self, t: int, quantile: float) -> tuple[float, float, float]:
        phase = t % len(self.seasonal)
        index = self.trend(t) + self.seasonal[phase]
        # Ошибка нового периода со средним числом отзывов + ошибка оценки линии.
        leverage = (
            1 / self.phase_weights[phase] + (t - self.phase_centers[phase]) ** 2 / self.time_ss
        )
        margin = quantile * sqrt(self.residual_variance * (1 / self.mean_weight + leverage))
        return index, index - margin, index + margin


def fit(observations: list[Observation], period: int) -> LinearForecast:
    """Общий наклон и свой уровень для каждой фазы. Без сезонности фаза одна."""
    groups: list[list[Observation]] = [[] for _ in range(period)]
    for point in observations:
        groups[point.t % period].append(point)

    weights = [sum(p.n for p in group) for group in groups]
    time_means = [fsum(p.n * p.t for p in g) / w for g, w in zip(groups, weights, strict=True)]
    index_means = [fsum(p.n * p.index for p in g) / w for g, w in zip(groups, weights, strict=True)]

    # Центрирование внутри каждой фазы исключает сезонную поправку из оценки наклона.
    time_ss = fsum(p.n * (p.t - time_means[p.t % period]) ** 2 for p in observations)
    covariance = fsum(
        p.n * (p.t - time_means[p.t % period]) * (p.index - index_means[p.t % period])
        for p in observations
    )
    slope = covariance / time_ss
    levels = [y - slope * t for t, y in zip(time_means, index_means, strict=True)]
    intercept = mean(levels)
    residual_ss = fsum(
        p.n * (p.index - slope * p.t - levels[p.t % period]) ** 2 for p in observations
    )
    return LinearForecast(
        intercept=intercept,
        slope=slope,
        seasonal=[level - intercept for level in levels],
        phase_centers=time_means,
        phase_weights=weights,
        time_ss=time_ss,
        residual_variance=residual_ss / (len(observations) - period - 1),
        mean_weight=sum(weights) / len(observations),
    )
