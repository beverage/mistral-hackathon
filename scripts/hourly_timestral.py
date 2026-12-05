"""Exploratory, not in PREREG-PRICES.md: Timestral-209M on the hourly German price, for every day of 2025.

Up to 30 September 2025 the day-ahead price was hourly (PRICE_DE_LU_HOURLY); from 1 October it is the mean of the
four quarter-hours of PRICE_DE_LU. Two steps:

    PYTHONPATH=. uv run python scripts/hourly_timestral.py --export     # ClickHouse -> data/history/prices/
    "C:/coding/Mistral Hackathon December/.venv/Scripts/python" scripts/hourly_timestral.py

The second runs with the old repo's virtualenv, which has torch and timestral. For each day D of 2025 it hands the
model the 4,096 hourly prices up to the last hour of D-1 in Berlin and asks for as many hours as D has (23 to 25).
Writes data/cache/local-forecast/PRICE_DE_LU_HOURLY/<D>.json: [{"step", "ts", "median", "q10", "q90", "q01",
"q99"}], ts as UTC text. Days already there are skipped.
"""
import argparse
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "data" / "history" / "prices" / "PRICE_DE_LU_HOURLY_2025.json"
OUT = ROOT / "data" / "cache" / "local-forecast" / "PRICE_DE_LU_HOURLY"
MODEL, CONTEXT, BERLIN, BATCH = "mistralai/Timestral-209M", 4096, ZoneInfo("Europe/Berlin"), 16
FIRST, LAST = date(2025, 1, 1), date(2025, 12, 31)
QUANTILES = {"median": 0.5, "q10": 0.1, "q90": 0.9, "q01": 0.01, "q99": 0.99}
HOUR = timedelta(hours=1)


def utc_midnight(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=BERLIN).astimezone(timezone.utc).replace(tzinfo=None)


def export() -> None:
    from hack.clickhouse import rows
    start = utc_midnight(FIRST) - CONTEXT * HOUR
    found = rows("SELECT toUnixTimestamp(ts) AS t, value AS p FROM hack.points WHERE series = 'PRICE_DE_LU_HOURLY' "
                 "AND ts >= {a:DateTime} AND ts < {b:DateTime} "
                 "UNION ALL SELECT toUnixTimestamp(toStartOfHour(ts)) AS t, avg(value) AS p FROM hack.points "
                 "WHERE series = 'PRICE_DE_LU' AND ts >= {b:DateTime} AND ts < {c:DateTime} GROUP BY t ORDER BY t",
                 {"a": f"{start:%Y-%m-%d %H:%M:%S}", "b": f"{utc_midnight(date(2025, 10, 1)):%Y-%m-%d %H:%M:%S}",
                  "c": f"{utc_midnight(LAST + timedelta(1)):%Y-%m-%d %H:%M:%S}"})
    stamps = [int(r["t"]) for r in found]
    expected = (utc_midnight(LAST + timedelta(1)) - start) // HOUR
    if len(stamps) != expected or any(b - a != 3600 for a, b in zip(stamps, stamps[1:])):
        raise SystemExit(f"{len(stamps)} hours read, {expected} expected without a gap")
    PRICES.parent.mkdir(parents=True, exist_ok=True)
    PRICES.write_text(json.dumps({"unix_seconds": stamps, "price": [float(r["p"]) for r in found]}))
    print(f"{len(stamps)} hourly prices from {start} UTC written to {PRICES}")


def forecast() -> None:
    import numpy as np
    import torch
    from timestral import TimestralForecaster
    raw = json.loads(PRICES.read_text())
    index = {datetime.fromtimestamp(s, timezone.utc).replace(tzinfo=None): n for n, s in enumerate(raw["unix_seconds"])}
    days = [FIRST + timedelta(n) for n in range((LAST - FIRST).days + 1)]
    todo = [day for day in days if not (OUT / f"{day}.json").exists()]
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = TimestralForecaster.from_pretrained(MODEL, device=device)
    OUT.mkdir(parents=True, exist_ok=True)
    for chunk in range(0, len(todo), BATCH):
        shapes = [(day, utc_midnight(day), (utc_midnight(day + timedelta(1)) - utc_midnight(day)) // HOUR)
                  for day in todo[chunk:chunk + BATCH]]
        contexts = [raw["price"][index[first] - CONTEXT:index[first]] for _, first, _ in shapes]
        assert all(len(c) == CONTEXT for c in contexts)
        made = model.forecast(np.array(contexts, dtype=np.float32), prediction_length=max(s for *_, s in shapes))
        cases = {key: made.quantile(q)[:, 0].cpu().numpy() for key, q in QUANTILES.items()}
        for row, (day, first, steps) in enumerate(shapes):
            out = [{"step": n + 1, "ts": f"{first + n * HOUR:%Y-%m-%d %H:%M:%S}",
                    **{key: round(float(cases[key][row, n]), 4) for key in QUANTILES}} for n in range(steps)]
            (OUT / f"{day}.json").write_text(json.dumps(out))
        print(f"{chunk + len(shapes)}/{len(todo)} days forecast on {device}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--export", action="store_true")
    export() if parser.parse_args().export else forecast()
