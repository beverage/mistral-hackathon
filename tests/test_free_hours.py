"""scripts/free_hours.py: free blocks picked on the forecast, scored on the real prices. No database."""
import random
from datetime import date, datetime, timedelta

from hack import battery
from scripts.free_hours import free_on_forecast, yesterday_plan

STEP = timedelta(minutes=15)
DAY, MIDNIGHT = date(2026, 11, 20), datetime(2026, 11, 19, 23, 0)  # winter time: Berlin is UTC+1


def steps(prices: dict) -> list[dict]:
    return [{"ts": at, "median": price} for at, price in prices.items()]


def test_a_perfect_forecast_earns_the_ceiling():
    model, bumpy = battery.load(), random.Random(7)
    real = {MIDNIGHT + n * STEP: bumpy.uniform(-40.0, 160.0) for n in range(96)}
    assert free_on_forecast(model, DAY, steps(real), real) == battery.best_free_plan(model, DAY, real)["value"]


def test_the_blocks_are_scored_on_the_real_prices_not_the_forecast():
    model = battery.load()
    forecast = {MIDNIGHT + n * STEP: 50.0 for n in range(96)}
    forecast.update({MIDNIGHT + n * STEP: 0.0 for n in range(8)})        # cheap 00:00 to 02:00 Berlin
    forecast.update({MIDNIGHT + n * STEP: 200.0 for n in range(72, 80)})  # dear 18:00 to 20:00 Berlin
    real = {at: 50.0 for at in forecast}  # the day came out flat: the cycle only loses its round-trip energy
    assert free_on_forecast(model, DAY, steps(forecast), real) == battery._euros(model["battery"], 8 * 50.0, 8 * 50.0)
    assert free_on_forecast(model, DAY, steps(forecast), real) < 0


def test_a_flat_forecast_holds():
    model = battery.load()
    flat = {MIDNIGHT + n * STEP: 50.0 for n in range(96)}
    assert free_on_forecast(model, DAY, steps(flat), flat) == 0.0


def test_yesterday_plan_on_a_day_like_yesterday_earns_the_ceiling():
    model, bumpy = battery.load(), random.Random(3)
    day = [bumpy.uniform(-40.0, 160.0) for _ in range(96)]
    known = {MIDNIGHT + n * STEP: day[n % 96] for n in range(-96, 96)}  # yesterday, then the same today
    assert yesterday_plan(model, DAY, known) == battery.best_free_plan(model, DAY, known)["value"]
