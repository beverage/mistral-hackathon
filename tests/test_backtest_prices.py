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


def forecast_of(prices: dict, swap: bool = False, band: float = 10):
    """A forecaster that knows the day's prices, or one whose medians are negated; q10 and q90 `band` away."""
    def forecaster(day):
        rows = [{"ts": at, "median": price, "q10": price - band, "q90": price + band} for at, price in prices.items()]
        if swap:
            for row in rows:
                row["median"] = -row["median"]
        return rows
    return forecaster


def test_forecast_only_takes_the_highest_median_and_is_scored_on_the_prices_the_day_had():
    prices = day_prices(DAYS[0], {1: 10.0, 5: 100.0})
    right = backtest_prices.backtest(MODEL, DAYS[:1], prices, forecast_of(prices), naive="midday")
    assert right["rows"][0]["forecast_only"] == "night" and right["forecast_only_eur"] == 800.0
    assert right["naive"] == "midday" and right["naive_eur"] == -50.0  # the naive action is given, not recomputed
    wrong = backtest_prices.backtest(MODEL, DAYS[:1], prices, forecast_of(prices, swap=True))
    assert wrong["rows"][0]["forecast_only"] != "night" and wrong["forecast_only_eur"] <= 0
    assert "Forecast only" in backtest_prices.show(right, "X", DAYS[0], DAYS[0])
    assert "850.00 EUR, 100.0% of the achievable gain" in backtest_prices.show(right, "X", DAYS[0], DAYS[0])


def test_the_last_whole_day_skips_a_day_with_a_missing_quarter_hour():
    prices = {**day_prices(DAYS[0], {}), **day_prices(DAYS[1], {}), **day_prices(DAYS[2], {})}
    assert backtest_prices.last_whole_day(MODEL, prices, DAYS[0]) == DAYS[2]
    prices.pop(max(prices))
    assert backtest_prices.last_whole_day(MODEL, prices, DAYS[0]) == DAYS[1]


def test_the_agent_row_scores_its_kept_answers_counts_a_missing_proposal_as_hold_and_lists_the_misses():
    prices = {**day_prices(DAYS[0], {1: 10.0, 5: 100.0}), **day_prices(DAYS[1], {11: 0.0, 16: 100.0}),
              **day_prices(DAYS[2], {})}
    answers = {DAYS[0]: {"action_id": "night"}, DAYS[1]: {"action_id": None}}  # no answer kept for the third day
    result = backtest_prices.backtest(MODEL, DAYS, prices, forecast_of(prices, band=200), "midday", answers)
    assert [row["agent"] for row in result["rows"]] == ["night", "hold"]
    assert result["agent_eur"] == 800.0 and result["naive_eur"] == 850.0
    assert result["rows"][0]["flagged"]  # charging at 210 and selling at -100 loses
    text = backtest_prices.show(result, "X", DAYS[0], DAYS[1])
    assert "Runs without a valid proposal, scored as hold: 1." in text
    assert "Risk checker's flags: 1; the flagged proposals earned 800.00 EUR" in text
    assert "Mean euros a day: 800.00 on flagged days, 0.00 on the others. On 1 of the 1 flagged days" in text
    assert "| 2026-09-02 | hold | 0.00 | 900.00 | 900.00 |" in text and "Misses: 1 days" in text


def test_a_sample_is_spread_over_the_days_from_the_first():
    days = backtest_prices.days(date(2026, 1, 1), date(2026, 1, 10))
    assert backtest_prices.spread(days, 5) == days[::2]
    assert backtest_prices.spread(days, None) == days and backtest_prices.spread(days, 20) == days
