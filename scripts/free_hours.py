"""Exploratory, not in PREREG-PRICES.md: what free charge and sell hours, picked on the forecast, would have earned.

Per day, battery.best_free_plan on Timestral's median (arm prices_only) picks the two blocks, and they are scored on
the prices the day had. Set against forecast only (the best of the fixed list on the median), hindsight over the
list and the ceiling (free blocks on the real prices). No Mistral call.

    PYTHONPATH=. uv run python scripts/free_hours.py
"""
from datetime import date, datetime

from hack import battery, price_forecast
from hack.backtest_prices import SERIES, backtest, days, load_prices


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


def main() -> None:
    model = battery.load()
    for label, first, last in (("development", date(2025, 11, 13), date(2026, 10, 15)),
                               ("held back", date(2026, 10, 16), date(2026, 12, 5))):
        prices = load_prices(SERIES, first, last, model)
        known = battery._by_time(prices)
        span = days(first, last)
        forecast = {day: price_forecast.steps_for(day, SERIES) for day in span}
        report = backtest(model, span, prices, naive="midday_to_evening", forecaster=forecast.get)
        free = sum(free_on_forecast(model, day, forecast[day], known) for day in span)
        ceiling = sum(battery.best_free_plan(model, day, known)["value"] for day in span)
        naive, gain = report["naive_eur"], report["hindsight_eur"] - report["naive_eur"]
        print(f"\n{label}: {len(span)} days, {first} to {last}. Euros.")
        print("| Policy | Euros | Captured of hindsight's gain over naive |\n| --- | ---: | ---: |")
        for name, euros in (("Naive: midday_to_evening every day", naive),
                            ("Forecast only: the fixed list, best median", report["forecast_only_eur"]),
                            ("**Free hours on the forecast median**", free),
                            ("Hindsight over the fixed list", report["hindsight_eur"]),
                            ("Ceiling: free hours on the real prices", ceiling)):
            print(f"| {name} | {euros:,.2f} | {(euros - naive) / gain:.1%} |")


if __name__ == "__main__":
    main()
