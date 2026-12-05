"""Exploratory, not in PREREG-PRICES.md: what free charge and sell hours, picked on the forecast, would have earned.

Per day, battery.best_free_plan on Timestral's median (arm prices_only) picks the two blocks, and they are scored on
the prices the day had. Set against naive, yesterday's plan (the free blocks that were best yesterday, done again
today: what an operator without a forecast does), forecast only (the best of the fixed list on the median),
hindsight over the list and the ceiling (free blocks on the real prices). No Mistral call.

The year 2025 is all hourly (scripts/hourly_timestral.py makes its prices and forecasts): each hour's price and
forecast stand for its four quarter-hours, so the battery's code runs unchanged.

    PYTHONPATH=. uv run python scripts/free_hours.py
"""
import json
from datetime import date, datetime, timedelta, timezone

from hack import battery, price_forecast
from hack.backtest_prices import SERIES, backtest, days, load_prices
from scripts import hourly_timestral


def free_on_forecast(model: dict, day: date, steps: list[dict], known: dict) -> float:
    """Euros the free blocks chosen on the forecast median earned on the real prices `known` (UTC -> price)."""
    median = {(s["ts"] if isinstance(s["ts"], datetime) else datetime.fromisoformat(s["ts"])): s["median"]
              for s in steps}
    plan = battery.best_free_plan(model, day, median)
    if plan["charge"] is None:
        return 0.0  # the forecast sees no cycle that pays: hold
    width, b = battery.window_steps(model["battery"]), model["battery"]
    total = {key: sum(known[plan[key] + n * battery.STEP] for n in range(width)) for key in ("charge", "discharge")}
    return battery._euros(b, total["charge"], total["discharge"])


def yesterday_plan(model: dict, day: date, known: dict) -> float:
    """Euros of yesterday's best free blocks, at the same local times today, on today's prices."""
    today, before = (battery.quarter_hours(d, model["battery"]) for d in (day, day - timedelta(1)))
    if len(today) != len(before):  # shortcut: a clock change, yesterday's best of the fixed list instead
        return battery.values(model, day, known)[battery.best_action(model, day - timedelta(1), known)[0]]
    return free_on_forecast(model, day, [{"ts": t, "median": known[u]} for t, u in zip(today, before)], known)


def four(at: datetime, n: int) -> datetime:
    return at + n * battery.STEP


def hourly_2025() -> tuple[dict, dict]:
    """UTC -> price on quarter-hours, and day -> forecast steps on quarter-hours, both from the hourly files."""
    raw = json.loads(hourly_timestral.PRICES.read_text())
    known = {four(datetime.fromtimestamp(t, timezone.utc).replace(tzinfo=None), n): price
             for t, price in zip(raw["unix_seconds"], raw["price"]) for n in range(4)}
    forecast = {}
    for path in sorted(hourly_timestral.OUT.glob("*.json")):
        forecast[date.fromisoformat(path.stem)] = [{**row, "ts": four(datetime.fromisoformat(row["ts"]), n)}
                                                   for row in json.loads(path.read_text()) for n in range(4)]
    return known, forecast


def main() -> None:
    model = battery.load()
    for label, first, last in (("year 2025, hourly", date(2025, 1, 1), date(2025, 12, 31)),
                               ("development", date(2025, 11, 13), date(2026, 10, 15)),
                               ("held back", date(2026, 10, 16), date(2026, 12, 5))):
        span = days(first, last)
        if first.year == 2025 and last.year == 2025:
            known, forecast = hourly_2025()
        else:
            known = battery._by_time(load_prices(SERIES, first - timedelta(1), last, model))  # the day before too
            forecast = {day: price_forecast.steps_for(day, SERIES) for day in span}
        report = backtest(model, span, known, naive="midday_to_evening", forecaster=forecast.get)
        naive, hindsight = report["naive_eur"], report["hindsight_eur"]
        rows = [("Naive: midday_to_evening every day", naive),
                ("Yesterday's plan: yesterday's best free hours, no forecast",
                 sum(yesterday_plan(model, day, known) for day in span)),
                ("Forecast only: the fixed list, best median", report["forecast_only_eur"]),
                ("**Free hours on the forecast median**",
                 sum(free_on_forecast(model, day, forecast[day], known) for day in span)),
                ("Hindsight over the fixed list", hindsight),
                ("Ceiling: free hours on the real prices",
                 report["ceiling_eur"])]
        print(f"\n{label}: {len(span)} days, {first} to {last}. Euros.")
        print("| Policy | Euros | Captured of hindsight's gain over naive |\n| --- | ---: | ---: |")
        for name, euros in rows:
            print(f"| {name} | {euros:,.2f} | {(euros - naive) / (hindsight - naive):.1%} |")


if __name__ == "__main__":
    main()
