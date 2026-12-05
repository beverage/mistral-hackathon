"""The day-ahead price forecast (hack/price_forecast.py): local days stored in UTC, and a forecast stored
once. No model service: the model call is replaced by made-up rows in the scratch database."""
import json
from datetime import date, datetime, timedelta, timezone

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
        price_forecast.steps_for(date(2026, 10, 15), arm="no_such_arm")
    with pytest.raises(ValueError):
        price_forecast.steps_for(date(2026, 10, 15), series="KAUB_W")


def test_error_table_on_made_up_prices(monkeypatch):
    """Every price is the local day of the month; Timestral's median is always 2 too high, so: its error is 2,
    yesterday's 1 and a week before's 7, and none of the prices is inside q10-q90 but all are inside q01-q99.
    26 October 2025 has 100 quarter-hours, and 15 October is stored twice by mistake but counted once."""
    db = clickhouse.DB
    monkeypatch.setattr(price_forecast, "DATABASE", db)
    for statement in (price_forecast.SQL / "forecast_steps.sql").read_text().split(";"):
        if statement.strip():
            clickhouse.run(statement)
    clickhouse.run(f"CREATE TABLE IF NOT EXISTS {db}.points (series LowCardinality(String), ts DateTime('UTC'), "
                   "value Float64) ENGINE = MergeTree ORDER BY (series, ts)")

    def local_day(ts):
        return ts.replace(tzinfo=timezone.utc).astimezone(price_forecast.BERLIN).day

    ts, end, points = price_forecast.asof_for(date(2025, 10, 8)), price_forecast.asof_for(date(2025, 10, 27)), []
    while ts < end:
        ts += timedelta(seconds=900)
        points.append({"series": "PRICE_TEST", "ts": f"{ts:%Y-%m-%d %H:%M:%S}", "value": local_day(ts)})
    clickhouse.run(f"INSERT INTO {db}.points FORMAT JSONEachRow",
                   data="\n".join(json.dumps(r) for r in points).encode())

    steps = []
    for day in (date(2025, 10, 15), date(2025, 10, 15), date(2025, 10, 16), date(2025, 10, 26)):
        asof = price_forecast.asof_for(day)
        for step in range(1, price_forecast.quarter_hours(day) + 1):
            at = asof + timedelta(seconds=900 * step)
            price = local_day(at)
            steps.append({"arm": "prices_only", "series": "PRICE_TEST", "asof": f"{asof:%Y-%m-%d %H:%M:%S}",
                          "step": step, "ts": f"{at:%Y-%m-%d %H:%M:%S}", "median": price + 2, "q10": price + 1,
                          "q90": price + 3, "q01": price - 5, "q99": price + 5, "model": "made-up"})
    clickhouse.run(f"INSERT INTO {db}.forecast_steps FORMAT JSONEachRow",
                   data="\n".join(json.dumps(r) for r in steps).encode())

    found = price_forecast.quarter_hour_rows("PRICE_TEST", date(2025, 10, 15), date(2025, 10, 26), points_db=db)
    assert sum(r["day"] == "2025-10-26" for r in found) == 100
    line = price_forecast.score("PRICE_TEST", found)
    assert (line["days"], line["quarter_hours"]) == (3, 96 + 96 + 100)
    assert line["timestral"] == pytest.approx(2)
    assert line["yesterday"] == pytest.approx(1)
    assert line["week_before"] == pytest.approx(7)
    assert line["pinball_timestral"] == pytest.approx((0.9 * 1 + 0.5 * 2 + 0.1 * 3) / 3)
    assert line["pinball_yesterday"] == pytest.approx((0.1 + 0.5 + 0.9) * 1 / 3)
    assert line["pinball_week_before"] == pytest.approx((0.1 + 0.5 + 0.9) * 7 / 3)
    assert (line["in80"], line["in98"]) == (0, 1)
    assert line["against_yesterday"]["verdict"] == "loses"
    assert line["against_yesterday"]["low"] == pytest.approx(1)
    assert line["against_week_before"]["verdict"] == "beats"
    assert line["against_week_before"]["difference"] == pytest.approx(-5)
    assert "no forecast" not in price_forecast.show(line, date(2025, 10, 15), date(2025, 10, 26))


def test_against_arm_compares_on_the_quarter_hours_both_have():
    """with_weather is 1 off the price, prices_only 3 off, on two days; a quarter-hour only one arm has is left out."""
    def made(error, stamps):
        return [{"day": ts[:10], "ts": ts, "price": 50.0, "median": 50.0 + error} for ts in stamps]

    both = ["2026-10-14 10:00:00", "2026-10-14 10:15:00", "2026-10-15 10:00:00", "2026-10-15 10:15:00"]
    a = price_forecast.against_arm("PRICE_TEST", made(1, both + ["2026-10-15 11:00:00"]), made(-3, both),
                                   "prices_only")
    assert a["quarter_hours"] == 4
    assert a["difference"] == pytest.approx(-2.0)
    assert a["low"] == pytest.approx(-2.0) and a["high"] == pytest.approx(-2.0)
    assert a["verdict"] == "beats"


def test_held_back_days_wait_for_prereg_prices(monkeypatch, tmp_path):
    """A forecast for a day after 15 October is refused while PREREG-PRICES.md is a draft, and let through once
    it is in force."""
    prereg = tmp_path / "PREREG-PRICES.md"
    monkeypatch.setattr(price_forecast, "PREREG_PRICES", prereg)
    assert not price_forecast.held_back_open()  # no file
    prereg.write_text("# Pre-registration\n\nStatus: draft\n")
    assert not price_forecast.held_back_open()
    folder = tmp_path / "forecasts"
    folder.mkdir()
    (folder / "2026-10-16.json").write_text("[]")
    monkeypatch.setattr(price_forecast, "_sql", lambda *a, **k: "")
    with pytest.raises(SystemExit, match="held back"):
        price_forecast.load_local(folder)
    prereg.write_text("# Pre-registration\n\nStatus: in force\n")
    assert price_forecast.held_back_open()
