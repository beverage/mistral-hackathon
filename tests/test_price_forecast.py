"""The day-ahead price forecast (hack/price_forecast.py): local days stored in UTC, and a forecast stored
once. No model service: the model call is replaced by made-up rows in the scratch database."""
from datetime import date, datetime, timedelta

import pytest

from hack import clickhouse, price_forecast


@pytest.mark.parametrize("day, asof, steps", [
    (date(2026, 10, 15), datetime(2026, 10, 14, 21, 45), 96),  # summer time
    (date(2026, 1, 15), datetime(2026, 1, 14, 22, 45), 96),    # winter time
    (date(2026, 3, 29), datetime(2026, 3, 28, 22, 45), 92),    # clocks forward: 23 hours
    (date(2026, 10, 25), datetime(2026, 10, 24, 21, 45), 100),  # clocks back: 25 hours
])
def test_asof_and_quarter_hours(day, asof, steps):
    assert price_forecast.asof_for(day) == asof
    assert price_forecast.quarter_hours(day) == steps


def test_steps_for_stores_once(monkeypatch):
    monkeypatch.setattr(price_forecast, "DATABASE", clickhouse.DB)
    calls = []

    def fake_make(day, series, arm):
        calls.append(day)
        asof = price_forecast.asof_for(day)
        for step in range(1, price_forecast.quarter_hours(day) + 1):
            clickhouse.insert("forecast_steps", {
                "arm": arm, "series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "step": step,
                "ts": f"{asof + timedelta(seconds=900 * step):%Y-%m-%d %H:%M:%S}",
                "median": 80.0 + step, "q10": 60.0, "q90": 100.0, "q01": 20.0, "q99": 150.0, "model": "made-up"})

    monkeypatch.setattr(price_forecast, "_make", fake_make)
    day = date(2026, 3, 29)
    first = price_forecast.steps_for(day)
    second = price_forecast.steps_for(day)
    assert calls == [day]
    assert first == second
    assert len(first) == 92
    assert first[0] == {"step": 1, "ts": datetime(2026, 3, 28, 23, 0), "median": 81.0,
                        "q10": 60.0, "q90": 100.0, "q01": 20.0, "q99": 150.0}
    assert first[-1]["ts"] == datetime(2026, 3, 29, 21, 45)  # the last quarter-hour, 23:45 local summer time


def test_steps_for_refuses_unknown_arm_and_series():
    with pytest.raises(ValueError):
        price_forecast.steps_for(date(2026, 10, 15), arm="with_weather")
    with pytest.raises(ValueError):
        price_forecast.steps_for(date(2026, 10, 15), series="KAUB_W")
