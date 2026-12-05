"""Timestral-209M on this laptop with the weather, arm with_weather: the same forecast as scripts/local_timestral.py
(vertical 2's), plus the nine WX_ series of scripts/pull_weather.py as covariates known over the context and the
delivery day. For a ClickHouse without aiForecastMultivariate.

    "C:/coding/Mistral Hackathon December/.venv/Scripts/python" scripts/local_timestral_weather.py [--days 337]

Reads data/history/prices/PRICE_DE_LU.json and data/history/weather/<CITY>.json. For each development day D: the
4,096 prices up to the last quarter-hour of D-1 in Berlin, and the weather over those quarter-hours and the
quarter-hours of D, as forecast the day before. Writes data/cache/local-forecast/PRICE_DE_LU-with_weather/<D>.json
in the shape `hack.price_forecast --load-local` stores. Days already there are skipped. Development days only,
unless PREREG-PRICES.md is in force: then --last may be a later day. --no-weather makes arm prices_only, in
data/cache/local-forecast/PRICE_DE_LU/, for the days vertical 2's scripts/local_timestral.py has not made.
Days are run in groups of the same length (92, 96 or 100 quarter-hours), so no day is shown the weather of D+1.
"""
import argparse
import json
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import torch
from timestral import TimestralForecaster

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "data" / "history" / "prices" / "PRICE_DE_LU.json"
WEATHER = ROOT / "data" / "history" / "weather"
OUT = ROOT / "data" / "cache" / "local-forecast" / "PRICE_DE_LU-with_weather"
PREREG_PRICES = ROOT / "PREREG-PRICES.md"
CITIES, VARIABLES = ("HAMBURG", "BERLIN", "MUNICH"), ("temperature_2m_previous_day1",
                                                     "wind_speed_100m_previous_day1",
                                                     "shortwave_radiation_previous_day1")
MODEL, CONTEXT, BERLIN, BATCH = "mistralai/Timestral-209M", 4096, ZoneInfo("Europe/Berlin"), 16
DEV_LAST = date(2026, 10, 15)
QUANTILES = {"median": 0.5, "q10": 0.1, "q90": 0.9, "q01": 0.01, "q99": 0.99}


def utc_midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=BERLIN).astimezone(timezone.utc).replace(tzinfo=None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=337)
    parser.add_argument("--last", type=date.fromisoformat, default=DEV_LAST)
    parser.add_argument("--no-weather", action="store_true", help="arm prices_only: no covariates")
    args = parser.parse_args()
    if args.last > DEV_LAST and not (PREREG_PRICES.exists()
                                     and "Status: in force" in PREREG_PRICES.read_text().splitlines()):
        raise SystemExit(f"{args.last} is held back: PREREG-PRICES.md is not in force")
    out = OUT.with_name("PRICE_DE_LU") if args.no_weather else OUT
    days = [args.last - timedelta(n) for n in range(args.days)][::-1]
    raw = json.loads(PRICES.read_text())
    stamps = [datetime.fromtimestamp(s, timezone.utc).replace(tzinfo=None) for s in raw["unix_seconds"]]
    index = {at: n for n, at in enumerate(stamps)}
    weather = []  # nine {UTC time: value}
    for city in CITIES:
        answer = json.loads((WEATHER / f"{city}.json").read_text())["minutely_15"]
        times = [datetime.fromisoformat(t) for t in answer["time"]]
        weather += [dict(zip(times, answer[variable])) for variable in VARIABLES]
    groups = defaultdict(list)  # steps -> [(day, first, context, covariates)]
    for day in days:
        if (out / f"{day}.json").exists():
            continue
        first = utc_midnight(day)
        steps = (utc_midnight(day + timedelta(1)) - first) // timedelta(minutes=15)
        end = index[first]  # the first quarter-hour of D: the context stops just before it
        context = raw["price"][end - CONTEXT:end]
        if len(context) != CONTEXT or any(p is None for p in context):
            raise SystemExit(f"{day}: fewer than {CONTEXT} prices before it")
        times = [first + n * timedelta(minutes=15) for n in range(-CONTEXT, steps)]
        covariates = [[series.get(t) for t in times] for series in weather]
        if any(v is None for row in covariates for v in row):
            raise SystemExit(f"{day}: weather missing over its context or the day")
        groups[steps].append((day, first, context, covariates))
    if not groups:
        print(f"all {len(days)} days already in {out}")
        return
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = TimestralForecaster.from_pretrained(MODEL, device=device)
    out.mkdir(parents=True, exist_ok=True)
    done = 0
    for steps, todo in groups.items():
        for start in range(0, len(todo), BATCH):
            batch = todo[start:start + BATCH]
            forecast = model.forecast(np.array([b[2] for b in batch], dtype=np.float32), prediction_length=steps,
                                      known_covariates=None if args.no_weather else
                                      np.array([b[3] for b in batch], dtype=np.float32))
            cases = {key: forecast.quantile(q)[:, 0].cpu().numpy() for key, q in QUANTILES.items()}
            for row, (day, first, *_) in enumerate(batch):
                steps_out = [{"step": n + 1, "ts": f"{first + n * timedelta(minutes=15):%Y-%m-%d %H:%M:%S}",
                        **{key: round(float(cases[key][row, n]), 4) for key in QUANTILES}} for n in range(steps)]
                (out / f"{day}.json").write_text(json.dumps(steps_out))
            done += len(batch)
            print(f"{done} days forecast on {device}", flush=True)
    print(f"{done} days written to {out}")


if __name__ == "__main__":
    main()
