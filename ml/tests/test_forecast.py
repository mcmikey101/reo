"""Контракт POST /v1/forecast и контрольные ряды REO-48."""

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

FIXTURES = Path(__file__).parent / "fixtures" / "forecast"
START = date(2026, 9, 7)


def series(length: int, days: int = 7) -> list[dict]:
    return [
        {"period": (START + timedelta(days=days * t)).isoformat(), "n": 10, "score_sum": 0}
        for t in range(length)
    ]


def post(client: TestClient, rows: list[dict], granularity: str = "week", **options) -> dict:
    response = client.post(
        "/v1/forecast", json={"granularity": granularity, "series": rows, **options}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_daily_contract_example(client: TestClient) -> None:
    body = json.loads((FIXTURES / "daily-request.json").read_text())
    expected = json.loads((FIXTURES / "daily-response.json").read_text())
    for _ in range(2):
        response = client.post("/v1/forecast", json=body)
        assert response.status_code == 200, response.text
        assert response.json() == expected

    wider = post(client, body["series"], "day", interval=0.95)
    for a, b in zip(expected["forecast"]["points"], wider["forecast"]["points"], strict=True):
        assert a["index"] == b["index"]
        assert b["lo"] < a["lo"] < a["index"] < a["hi"] < b["hi"]


def test_short_contract_example(client: TestClient) -> None:
    rows = series(3)
    for row, (n, score) in zip(rows, [(23, 9.4), (0, 0), (31, 14.2)], strict=True):
        row.update(n=n, score_sum=score)
    result = post(client, rows)
    assert result["status"] == "insufficient_data"
    assert result["history"] == [
        dict(period=row["period"], n=row["n"], index=index, trend=None, seasonal=None)
        for row, index in zip(rows, [70.4, None, 72.9], strict=True)
    ]
    unavailable = {"available": False, "reason": "history_too_short"}
    assert result["trend"] == {**unavailable, "direction": None, "change_per_period": None}
    assert result["forecast"] == {**unavailable, "model": None, "points": []}
    assert result["seasonality"] == {**unavailable, "period": None}


@pytest.mark.parametrize(
    ("granularity", "step", "trend", "forecast", "seasonal", "period"),
    [("week", 7, 8, 12, 104, 52), ("day", 1, 28, 42, 56, 7)],
)
def test_thresholds_and_defaults(
    client: TestClient,
    granularity: str,
    step: int,
    trend: int,
    forecast: int,
    seasonal: int,
    period: int,
) -> None:
    for length in [trend - 1, trend, forecast - 1, forecast, seasonal - 1, seasonal]:
        result = post(client, series(length, step), granularity)
        expected = (
            "insufficient_data" if length < trend else "partial" if length < seasonal else "ok"
        )
        assert result["status"] == expected
        for name, minimum in [("trend", trend), ("forecast", forecast), ("seasonality", seasonal)]:
            component = result[name]
            assert component["available"] == (length >= minimum)
            assert component["reason"] == (None if length >= minimum else "history_too_short")

        assert result["trend"]["direction"] == ("flat" if length >= trend else None)
        assert result["seasonality"]["period"] == (period if length >= seasonal else None)
        future = result["forecast"]["points"]
        assert len(future) == (4 if length >= forecast else 0)
        for t, point in enumerate(future, start=length):
            assert point == {
                "period": (START + timedelta(days=step * t)).isoformat(),
                "index": 50.0,
                "lo": 50.0,
                "hi": 50.0,
            }


def test_empty_series(client: TestClient) -> None:
    result = post(client, [])
    assert result["history"] == []
    assert result["status"] == "insufficient_data"
    assert all(
        result[key]["reason"] == "history_too_short" for key in ("forecast", "trend", "seasonality")
    )


def test_sparse_cutoff_and_calendar_steps(client: TestClient) -> None:
    rows = series(24)
    # Пропуски занимают ровно половину ряда, включая последнюю неделю.
    for t, row in enumerate(rows):
        if t % 2:
            row["n"] = 0
        else:
            row.update(n=100, score_sum=2 * t)
    result = post(client, rows, horizon=1)
    assert result["status"] == "partial"
    assert result["history"][-1] == {
        "period": rows[-1]["period"],
        "n": 0,
        "index": None,
        "trend": 73.0,
        "seasonal": None,
    }
    assert result["forecast"]["points"] == [
        {"period": (START + timedelta(weeks=24)).isoformat(), "index": 74.0, "lo": 74.0, "hi": 74.0}
    ]

    rows[0].update(n=0, score_sum=0)
    result = post(client, rows)
    assert result["status"] == "insufficient_data"
    assert all(
        result[key]["reason"] == "too_sparse" for key in ("forecast", "trend", "seasonality")
    )
    assert result["forecast"]["points"] == []
    for t, point in enumerate(result["history"]):
        assert point == dict(
            period=rows[t]["period"],
            n=rows[t]["n"],
            index=50 + t if rows[t]["n"] else None,
            trend=None,
            seasonal=None,
        )


def test_season_needs_repeated_phases(client: TestClient) -> None:
    rows = series(70, days=1)
    for row in rows[7::7]:
        row["n"] = 0  # Наблюдался только один понедельник.
    result = post(client, rows, "day")
    assert result["status"] == "partial"
    assert result["seasonality"] == {"available": False, "period": None, "reason": "too_sparse"}
    assert result["forecast"]["model"] == "weighted_linear"
    assert all(point["seasonal"] is None for point in result["history"])


def test_weekly_season_keeps_phase_across_gaps(client: TestClient) -> None:
    rows = series(106)
    for t, row in enumerate(rows):
        seasonal = -4 if t % 52 < 26 else 4
        index = 40 + 0.2 * t + seasonal
        n = 10 * (1 + t % 3)
        row.update(n=n, score_sum=n * (index / 50 - 1))
    for t in (0, 105):
        rows[t].update(n=0, score_sum=0)

    result = post(client, rows, horizon=1)
    assert result["status"] == "ok"
    assert result["seasonality"]["period"] == 52
    assert result["trend"]["change_per_period"] == 0.2
    assert result["history"][-1] == {
        "period": rows[-1]["period"],
        "n": 0,
        "index": None,
        "trend": 61.0,
        "seasonal": -4.0,
    }
    assert result["forecast"]["points"][0]["index"] == 57.2


def test_forecast_weights_periods_by_review_count(client: TestClient) -> None:
    rows = series(12)
    rows[-1].update(n=10, score_sum=-10)
    equal = post(client, rows)
    rows[-1].update(n=1, score_sum=-1)
    weighted = post(client, rows)
    assert equal["trend"]["direction"] == weighted["trend"]["direction"] == "down"
    assert equal["history"][-1]["index"] == weighted["history"][-1]["index"] == 0
    assert equal["trend"]["change_per_period"] < weighted["trend"]["change_per_period"] < 0
    assert equal["forecast"]["points"][0]["index"] < weighted["forecast"]["points"][0]["index"]


@pytest.mark.parametrize(("sign", "bound"), [(1, 100), (-1, 0)])
def test_forecast_clips_to_index_scale(client: TestClient, sign: int, bound: int) -> None:
    rows = series(12)
    for t, row in enumerate(rows):
        row.update(n=11, score_sum=sign * (2 * t - 11))
    result = post(client, rows, horizon=12)
    assert len(result["forecast"]["points"]) == 12
    for point in result["forecast"]["points"]:
        assert point["lo"] == point["index"] == point["hi"] == bound


@pytest.mark.parametrize(
    "options",
    [
        {"granularity": "month"},
        {"horizon": 0},
        {"horizon": 13},
        {"horizon": True},
        {"interval": 0.9},
        {"series": [series(2)[0]] * 2},
        {"series": series(3)[::2]},
        {"series": list(reversed(series(2)))},
    ],
)
def test_invalid_request(client: TestClient, options: dict) -> None:
    body = {"series": series(12), "granularity": "week", **options}
    response = client.post("/v1/forecast", json=body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    "fields",
    [
        {"n": -1},
        {"n": 0, "score_sum": 1},
        {"n": 1, "score_sum": -1.1},
        {"n": 0.5},
        {"score_sum": "NaN"},
        {"score_sum": True},
        {"period": "2026-09-08"},
        {"period": "2026-09-07T00:00:00"},
        {"period": 0},
        {"period": "9999-12-27"},
    ],
)
def test_invalid_aggregate(client: TestClient, fields: dict) -> None:
    body = {"granularity": "week", "series": [{**series(1)[0], **fields}]}
    response = client.post("/v1/forecast", json=body)
    assert response.status_code == 422
    assert response.json()["error"]["details"]["errors"]
