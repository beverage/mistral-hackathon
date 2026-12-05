"""The battery's arithmetic, on made-up prices and a made-up list of actions.

Every price here is invented and every UTC time is written out by hand, so the tests do not lean on the code's
own reading of the Paris clock. Only the tests that say so read config/battery.toml. The figures in the
comments: a full charge buys 10 MWh, 1.25 MWh in each quarter-hour, and 90% of it, 9 MWh, is sold.
"""
import random
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from hack import battery

STEP = timedelta(minutes=15)
MODEL = {"battery": {"energy_mwh": 10.0, "power_mw": 5.0, "round_trip_efficiency": 0.90, "cycles_per_day": 1,
                     "zone": "Europe/Paris"},
         "action": [{"id": "hold"},
                    {"id": "night", "charge": "03:00", "discharge": "07:00"},
                    {"id": "midday", "charge": "13:00", "discharge": "18:00"}]}

# An ordinary day, in summer time: 1 September 2026 runs from 22:00 UTC the evening before, and 03:00, 07:00,
# 13:00 and 18:00 in Paris are 01:00, 05:00, 11:00 and 16:00 UTC.
DAY, MIDNIGHT = date(2026, 9, 1), datetime(2026, 8, 31, 22, 0)
# The clocks go forward on 29 March 2026 (92 quarter-hours) and back on 25 October 2026 (100).
FORWARD, FORWARD_MIDNIGHT = date(2026, 3, 29), datetime(2026, 3, 28, 23, 0)
BACK, BACK_MIDNIGHT = date(2026, 10, 25), datetime(2026, 10, 24, 22, 0)


def prices(first: datetime, steps: int, base: float, *blocks: tuple) -> dict:
    """`steps` quarter-hours from the UTC time `first` at `base`, with each two-hour (UTC start, price) block
    laid over them."""
    found = {first + n * STEP: base for n in range(steps)}
    for start, price in blocks:
        found.update({start + n * STEP: price for n in range(8)})
    return found


def test_on_a_flat_day_no_pair_is_worth_more_than_doing_nothing():
    flat = prices(MIDNIGHT, 96, 50.0)
    # 9 MWh sold at 50 is 450, 10 MWh bought at 50 is 500
    assert battery.values(MODEL, DAY, flat) == {"hold": 0.0, "night": -50.0, "midday": -50.0}
    assert battery.best_action(MODEL, DAY, flat) == ("hold", 0.0)
    assert battery.best_free_plan(MODEL, DAY, flat) == {"charge": None, "discharge": None, "value": 0.0}
    free = prices(MIDNIGHT, 96, 0.0)
    assert battery.best_action(MODEL, DAY, free) == ("hold", 0.0)  # everything is worth 0: the tie goes to hold


def test_on_a_flat_day_no_pair_of_the_shipped_list_is_worth_more_than_doing_nothing():
    shipped, flat = battery.load(), prices(MIDNIGHT, 96, 50.0)
    worth = battery.values(shipped, DAY, flat)
    assert len(worth) > 1 and all(euros < 0 for action, euros in worth.items() if action != "hold")
    assert battery.best_action(shipped, DAY, flat) == ("hold", 0.0)


def test_a_known_spread_gives_the_euros_worked_out_by_hand():
    spread = prices(MIDNIGHT, 96, 60.0, (datetime(2026, 9, 1, 1, 0), 20.0), (datetime(2026, 9, 1, 5, 0), 100.0))
    assert battery.value(MODEL, "night", DAY, spread) == 700.0  # 9 x 100 = 900 sold, 10 x 20 = 200 bought
    assert battery.value(MODEL, "midday", DAY, spread) == -60.0  # 9 x 60 = 540 sold, 10 x 60 = 600 bought
    assert battery.value(MODEL, "hold", DAY, spread) == 0.0
    assert battery.best_action(MODEL, DAY, spread) == ("night", 700.0)


def test_each_quarter_hour_is_paid_at_its_own_price():
    uneven = prices(MIDNIGHT, 96, 60.0)
    for n in range(8):
        uneven[datetime(2026, 9, 1, 1, 0) + n * STEP] = 10.0 + 2 * n  # 10, 12 ... 24: they add up to 136
        uneven[datetime(2026, 9, 1, 5, 0) + n * STEP] = 80.0 + 5 * n  # 80, 85 ... 115: they add up to 780
    # bought: 1.25 MWh x 136 = 170. sold: 1.25 MWh x 0.9 x 780 = 877.5
    assert battery.value(MODEL, "night", DAY, uneven) == 707.5


def test_negative_prices_pay_the_battery_to_charge_and_charge_it_to_sell():
    paid = prices(MIDNIGHT, 96, 60.0, (datetime(2026, 9, 1, 1, 0), -20.0), (datetime(2026, 9, 1, 5, 0), 30.0))
    assert battery.value(MODEL, "night", DAY, paid) == 470.0  # 9 x 30 = 270 sold, 10 x 20 = 200 received to charge
    both = prices(MIDNIGHT, 96, 60.0, (datetime(2026, 9, 1, 1, 0), -50.0), (datetime(2026, 9, 1, 5, 0), -10.0))
    assert battery.value(MODEL, "night", DAY, both) == 410.0  # 10 x 50 = 500 received, 9 x 10 = 90 paid to sell


def test_on_a_flat_negative_day_the_energy_lost_is_energy_paid_for():
    # Worth knowing before anyone reads a total: below zero the 10% lost earns. 10 x 10 received, 9 x 10 paid.
    below = prices(MIDNIGHT, 96, -10.0)
    assert battery.values(MODEL, DAY, below) == {"hold": 0.0, "night": 10.0, "midday": 10.0}
    assert battery.best_action(MODEL, DAY, below) == ("night", 10.0)  # the first of the two in the list
    assert battery.best_free_plan(MODEL, DAY, below) == {  # the earliest pair of the day
        "charge": datetime(2026, 8, 31, 22, 0), "discharge": datetime(2026, 9, 1, 0, 0), "value": 10.0}


def test_the_day_the_clocks_go_forward_has_92_quarter_hours_and_its_windows_move_in_utc():
    times = battery.quarter_hours(FORWARD, MODEL["battery"])
    assert (len(times), times[0], times[-1]) == (92, datetime(2026, 3, 28, 23, 0), datetime(2026, 3, 29, 21, 45))
    assert battery.window(date(2026, 3, 28), "03:00", MODEL["battery"])[0] == datetime(2026, 3, 28, 2, 0)  # winter
    opened = battery.window(FORWARD, "03:00", MODEL["battery"])
    assert (len(opened), opened[0], opened[-1]) == (8, datetime(2026, 3, 29, 1, 0), datetime(2026, 3, 29, 2, 45))
    # 03:00 to 05:00 and 07:00 to 09:00 in Paris are 01:00 to 03:00 and 05:00 to 07:00 UTC from this day on. An
    # hour out either way and half of each window would land on the price of 60.
    spread = prices(FORWARD_MIDNIGHT, 92, 60.0,
                    (datetime(2026, 3, 29, 1, 0), 20.0), (datetime(2026, 3, 29, 5, 0), 100.0))
    assert battery.value(MODEL, "night", FORWARD, spread) == 700.0


def test_the_day_the_clocks_go_back_has_100_quarter_hours_and_its_windows_move_in_utc():
    times = battery.quarter_hours(BACK, MODEL["battery"])
    assert (len(times), times[0], times[-1]) == (100, datetime(2026, 10, 24, 22, 0), datetime(2026, 10, 25, 22, 45))
    assert battery.window(date(2026, 10, 24), "03:00", MODEL["battery"])[0] == datetime(2026, 10, 24, 1, 0)  # summer
    assert battery.window(BACK, "03:00", MODEL["battery"])[0] == datetime(2026, 10, 25, 2, 0)
    # 03:00 to 05:00 and 07:00 to 09:00 in Paris are 02:00 to 04:00 and 06:00 to 08:00 UTC from this day on.
    spread = prices(BACK_MIDNIGHT, 100, 60.0,
                    (datetime(2026, 10, 25, 2, 0), 20.0), (datetime(2026, 10, 25, 6, 0), 100.0))
    assert battery.value(MODEL, "night", BACK, spread) == 700.0


def test_the_free_plan_reaches_every_quarter_hour_of_both_clock_change_days():
    # Cheap across the hour the clock skips (01:00 to 04:00 in Paris, two hours long), dear in the day's last two.
    forward = prices(FORWARD_MIDNIGHT, 92, 60.0,
                     (datetime(2026, 3, 29, 0, 0), 20.0), (datetime(2026, 3, 29, 20, 0), 100.0))
    assert battery.best_free_plan(MODEL, FORWARD, forward) == {
        "charge": datetime(2026, 3, 29, 0, 0), "discharge": datetime(2026, 3, 29, 20, 0), "value": 700.0}
    # Cheap in the hour the clock plays twice (02:00 to 03:00 in Paris, two hours long), dear in the day's last two.
    back = prices(BACK_MIDNIGHT, 100, 60.0,
                  (datetime(2026, 10, 25, 0, 0), 20.0), (datetime(2026, 10, 25, 21, 0), 100.0))
    assert battery.best_free_plan(MODEL, BACK, back) == {
        "charge": datetime(2026, 10, 25, 0, 0), "discharge": datetime(2026, 10, 25, 21, 0), "value": 700.0}
    assert battery.best_action(MODEL, BACK, back) == ("hold", 0.0)  # what the fixed list gives up that day: 700


def test_the_free_plan_finds_blocks_the_list_does_not_have_on_any_quarter_hour():
    off_list = prices(MIDNIGHT, 96, 60.0, (datetime(2026, 9, 1, 8, 15), 20.0), (datetime(2026, 9, 1, 12, 30), 100.0))
    assert battery.best_free_plan(MODEL, DAY, off_list) == {
        "charge": datetime(2026, 9, 1, 8, 15), "discharge": datetime(2026, 9, 1, 12, 30), "value": 700.0}
    assert battery.best_action(MODEL, DAY, off_list) == ("hold", 0.0)


def test_the_free_plan_cannot_sell_before_it_buys():
    falling = prices(MIDNIGHT, 96, 20.0)
    falling.update({MIDNIGHT + n * STEP: 100.0 for n in range(32)})  # dear until 08:00, cheap for the rest of the day
    assert battery.best_free_plan(MODEL, DAY, falling) == {"charge": None, "discharge": None, "value": 0.0}


def test_the_free_plan_is_never_worth_less_than_the_best_of_the_shipped_list():
    shipped, bumpy = battery.load(), random.Random(5)
    for day, first, steps in ((DAY, MIDNIGHT, 96), (FORWARD, FORWARD_MIDNIGHT, 92), (BACK, BACK_MIDNIGHT, 100)):
        made_up = {first + n * STEP: bumpy.uniform(-40.0, 160.0) for n in range(steps)}
        free, (_, listed) = battery.best_free_plan(shipped, day, made_up), battery.best_action(shipped, day, made_up)
        assert free["value"] >= listed >= 0 and free["value"] > 0


def test_a_missing_price_is_refused_and_not_guessed():
    holed = prices(MIDNIGHT, 96, 50.0)
    del holed[datetime(2026, 9, 1, 1, 30)]  # in the night charge window
    with pytest.raises(battery.MissingPrice, match="2026-09-01 01:30 UTC"):
        battery.value(MODEL, "night", DAY, holed)
    assert battery.value(MODEL, "midday", DAY, holed) == -50.0  # its own two windows are whole
    with pytest.raises(battery.MissingPrice):
        battery.best_free_plan(MODEL, DAY, holed)  # needs the whole day
    with pytest.raises(LookupError, match="no action 'sell_everything'"):
        battery.value(MODEL, "sell_everything", DAY, holed)


def test_prices_may_come_as_pairs_and_with_a_zone():
    spread = prices(MIDNIGHT, 96, 60.0, (datetime(2026, 9, 1, 1, 0), 20.0), (datetime(2026, 9, 1, 5, 0), 100.0))
    in_utc = [(at.replace(tzinfo=timezone.utc), price) for at, price in spread.items()]
    in_paris = [(at.astimezone(ZoneInfo("Europe/Paris")), price) for at, price in in_utc]
    assert battery.value(MODEL, "night", DAY, in_utc) == battery.value(MODEL, "night", DAY, in_paris) == 700.0


def test_the_shipped_file_has_the_decided_size_and_a_list_the_gate_can_take():
    shipped = battery.load()  # load() runs check(): the rules written in the file hold
    assert shipped["battery"]["energy_mwh"] == 10.0  # decided; the power and the efficiency are assumptions
    assert shipped["action"][0]["id"] == "hold"
    for action in shipped["action"]:
        assert action["id"] and action["description"]  # the shape of config/actions.toml
    for action in shipped["action"][1:]:  # the words a person approves name the times the code uses
        assert f"Charge from {action['charge']}" in action["description"]
        assert f"sell from {action['discharge']}" in action["description"]


@pytest.mark.parametrize("change, refused", [
    ({"action": [{"id": "early", "charge": "02:00", "discharge": "07:00"}]}, "before 03:00"),
    ({"action": [{"id": "overlap", "charge": "03:00", "discharge": "04:45"}]}, "once the charge has closed"),
    ({"action": [{"id": "past_midnight", "charge": "18:00", "discharge": "22:15"}]}, "closes by midnight"),
    ({"action": [{"id": "odd", "charge": "03:10", "discharge": "07:00"}]}, "on a quarter-hour"),
    ({"action": [{"id": "night", "charge": "03:00", "discharge": "18:00"}]}, "names every action once"),
    ({"battery": {"cycles_per_day": 2}}, "cycles_per_day must be 1"),
    ({"battery": {"power_mw": 4.4}}, "whole number of quarter-hours"),
])
def test_a_list_that_breaks_a_rule_is_refused(change, refused):
    broken = {"battery": {**MODEL["battery"], **change.get("battery", {})},
              "action": MODEL["action"] + change.get("action", [])}
    with pytest.raises(ValueError, match=refused):
        battery.check(broken)


def test_the_made_up_list_keeps_the_rules_and_one_that_does_not_start_with_hold_is_refused():
    battery.check(MODEL)
    with pytest.raises(ValueError, match="starts with 'hold'"):
        battery.check({**MODEL, "action": MODEL["action"][1:]})


def test_forecast_values_price_the_low_case_against_the_battery_and_hold_at_zero():
    median = prices(MIDNIGHT, 96, 50.0, (datetime(2026, 9, 1, 1), 10.0), (datetime(2026, 9, 1, 5), 100.0))
    # a band of 50 either side of the median; ts as text, the way fetch_forecast returns it
    steps = [{"ts": f"{at:%Y-%m-%d %H:%M:%S}", "median": price, "q10": price - 50, "q90": price + 50}
             for at, price in median.items()]
    worth = battery.forecast_values(MODEL, DAY, steps)
    assert list(worth) == ["hold", "night", "midday"]
    assert worth["hold"] == {"median": 0.0, "low": 0.0, "high": 0.0}
    # night: median 10 * (90 - 10); low buys at 60 and sells at 50; high buys at -40 and sells at 150
    assert worth["night"] == {"median": 800.0, "low": -150.0, "high": 1750.0}
    assert worth["night"]["median"] == battery.value(MODEL, "night", DAY, median)
    assert worth["midday"] == {"median": -50.0, "low": -1000.0, "high": 900.0}
    with pytest.raises(battery.MissingPrice):
        battery.forecast_values(MODEL, DAY, steps[:10])
