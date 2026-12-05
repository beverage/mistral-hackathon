"""The prices backtest on three made-up days with a known answer. No database, no model.

A full charge buys 1.25 MWh in each of 8 quarter-hours and sells 90% of it: an action earns
10 * (0.9 * discharge price - charge price) on flat windows. At 50 everywhere every action earns -50.
"""
from datetime import date, datetime, timedelta

from hack import backtest_prices

MODEL = {"battery": {"energy_mwh": 10.0, "power_mw": 5.0, "round_trip_efficiency": 0.90, "cycles_per_day": 1,
                     "zone": "Europe/Paris"},
         "action": [{"id": "hold"},
                    {"id": "night", "charge": "03:00", "discharge": "07:00"},
                    {"id": "midday", "charge": "13:00", "discharge": "18:00"}]}
DAYS = [date(2026, 9, 1), date(2026, 9, 2), date(2026, 9, 3)]


def day_prices(day: date, blocks: dict[int, float]) -> dict:
    """96 quarter-hours at 50, from local midnight (22:00 UTC the evening before, in summer time); `blocks`
    sets the 8 quarter-hours from a UTC hour to another price."""
    midnight = datetime.combine(day - timedelta(1), datetime.min.time()) + timedelta(hours=22)
    out = {midnight + n * timedelta(minutes=15): 50.0 for n in range(96)}
    for hour, price in blocks.items():
        start = datetime.combine(day, datetime.min.time()) + timedelta(hours=hour)
        out.update({start + n * timedelta(minutes=15): price for n in range(8)})
    return out


def test_three_days_with_a_known_answer():
    prices = {**day_prices(DAYS[0], {1: 10.0, 5: 100.0}),   # night: 10 * (90 - 10) = 800
              **day_prices(DAYS[1], {11: 0.0, 16: 100.0}),  # midday: 10 * (90 - 0) = 900
              **day_prices(DAYS[2], {})}                    # nothing earns: hold
    result = backtest_prices.backtest(MODEL, DAYS, prices)
    assert result["totals"] == {"hold": 0.0, "night": 700.0, "midday": 800.0}
    assert result["naive"] == "midday" and result["naive_eur"] == 800.0
    assert [row["hindsight"] for row in result["rows"]] == ["night", "midday", "hold"]
    assert result["hindsight_eur"] == 1700.0
    assert result["ceiling_eur"] == 1700.0
    assert "Share of the ceiling the list reaches: 100.0%." in backtest_prices.show(result, "X", DAYS[0], DAYS[-1])


def test_a_tie_goes_to_hold():
    result = backtest_prices.backtest(MODEL, DAYS[2:], day_prices(DAYS[2], {}))
    assert result["naive"] == "hold" and result["rows"][0]["hindsight"] == "hold"
