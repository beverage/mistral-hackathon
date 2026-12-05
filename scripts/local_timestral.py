"""Timestral-209M on this laptop, for the forecast-only row while the stack's ClickHouse is out of reach.

    "C:/coding/Mistral Hackathon December/.venv/Scripts/python" scripts/local_timestral.py [--days 60]

Runs with the old repo's virtualenv, which has torch and timestral; this repo's does not, so CI stays light.
Reads data/history/prices/PRICE_DE_LU.json (scripts/pull_prices.py) and, for each of the last --days
development days D, hands the model the 4,096 prices up to the last quarter-hour of D-1 in Berlin and asks for
as many steps as D has. Writes data/cache/local-forecast/PRICE_DE_LU/<D>.json: [{"step", "ts", "median", "q10",
"q90", "q01", "q99"}], ts as UTC text, the shape forecast.fetch_forecast returns. Days already there are skipped.
Development days only: no price after 15 October 2026 is read.

shortcut: same weights and context as aiForecast() in ClickHouse, but not the same code path, so figures may
differ a little from the stored forecasts of vertical 1; use price_forecast.steps_for once the stack is reachable.
"""
import argparse
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import torch
from timestral import TimestralForecaster

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "data" / "history" / "prices" / "PRICE_DE_LU.json"
OUT = ROOT / "data" / "cache" / "local-forecast" / "PRICE_DE_LU"
MODEL, CONTEXT, BERLIN = "mistralai/Timestral-209M", 4096, ZoneInfo("Europe/Berlin")
DEV_LAST = date(2026, 10, 15)
QUANTILES = {"median": 0.5, "q10": 0.1, "q90": 0.9, "q01": 0.01, "q99": 0.99}


def utc_midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=BERLIN).astimezone(timezone.utc).replace(tzinfo=None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=60)
    days = [DEV_LAST - timedelta(n) for n in range(parser.parse_args().days)][::-1]
    raw = json.loads(PRICES.read_text())
    stamps = [datetime.fromtimestamp(s, timezone.utc).replace(tzinfo=None) for s in raw["unix_seconds"]]
    index = {at: n for n, at in enumerate(stamps)}
    todo = [day for day in days if not (OUT / f"{day}.json").exists()]
    if not todo:
        print(f"all {len(days)} days already in {OUT}")
        return
    contexts, shapes = [], []
    for day in todo:
        first = utc_midnight(day)
        steps = (utc_midnight(day + timedelta(1)) - first) // timedelta(minutes=15)
        end = index[first]  # the first quarter-hour of D: the context stops just before it
        context = raw["price"][end - CONTEXT:end]
        if len(context) != CONTEXT or any(p is None for p in context):
            raise SystemExit(f"{day}: fewer than {CONTEXT} prices before it")
        contexts.append(context)
        shapes.append((day, first, steps))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = TimestralForecaster.from_pretrained(MODEL, device=device)
    forecast = model.forecast(np.array(contexts, dtype=np.float32), prediction_length=max(s for *_, s in shapes))
    cases = {key: forecast.quantile(q)[:, 0].cpu().numpy() for key, q in QUANTILES.items()}
    OUT.mkdir(parents=True, exist_ok=True)
    for row, (day, first, steps) in enumerate(shapes):
        out = [{"step": n + 1, "ts": f"{first + n * timedelta(minutes=15):%Y-%m-%d %H:%M:%S}",
                **{key: round(float(cases[key][row, n]), 4) for key in QUANTILES}} for n in range(steps)]
        (OUT / f"{day}.json").write_text(json.dumps(out))
    print(f"{len(todo)} days forecast on {device}, written to {OUT}")


if __name__ == "__main__":
    main()
