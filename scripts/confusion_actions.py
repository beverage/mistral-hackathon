"""Exploratory, not in PREREG-PRICES.md: per day, the action the forecast alone picks (highest median) against
the best action in hindsight, for both arms, on development and held-back days. No Mistral call.

    PYTHONPATH=. uv run python scripts/confusion_actions.py
"""
from collections import Counter
from datetime import date
from hack import battery, price_forecast
from hack.backtest_prices import backtest, days, load_prices, SERIES
model = battery.load()
ids = [a["id"] for a in model["action"]]
for label, first, last in (("development", date(2025, 11, 13), date(2026, 10, 15)),
                           ("held back", date(2026, 10, 16), date(2026, 12, 5))):
    prices = load_prices(SERIES, first, last, model)
    for arm in ("prices_only", "with_weather"):
        r = backtest(model, days(first, last), prices, naive="midday_to_evening", forecaster=lambda d: price_forecast.steps_for(d, SERIES, arm))
        n = Counter((row["forecast_only"], row["hindsight"]) for row in r["rows"])
        right = sum(v for (a, b), v in n.items() if a == b)
        print(f"\n{label}, {arm}: {len(r['rows'])} days, right action {right} ({right/len(r['rows']):.0%}), "
              f"forecast only {r['forecast_only_eur']:,.0f} EUR, hindsight {r['hindsight_eur']:,.0f}, naive ({r['naive']}) {r['naive_eur']:,.0f}")
        print("chosen vs best |" + "|".join(f"{i[:14]:>14}" for i in ids))
        for a in ids:
            print(f"{a[:14]:>14} |" + "|".join(f"{n[(a, b)]:>14}" for b in ids))
