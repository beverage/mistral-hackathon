#!/usr/bin/env python3
"""Time sql/forecast.sql across context lengths and horizons.

    uv run python scripts/time_forecast.py
    uv run python scripts/time_forecast.py KAUB_W "2026-10-08 03:00:00"

Each cell is the wall time of one SQL request to the ClickHouse on port 8125,
which fetches the history and calls the model once. Every run moves `asof` back
one step, so no two requests send the same history. Standard library only.
"""
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLICKHOUSE = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8125")

CONTEXTS = (512, 4096, 8192, 16384)
HORIZONS = (24, 96)
RUNS = 5
STEP_S = 900
TIMEOUT_S = 200  # the SQL function itself gives up after 190 s


def forecast(series: str, asof: datetime, context: int, horizon: int) -> tuple[float, int, str]:
    """Returns (seconds, rows returned, error text)."""
    params = {
        "param_series": series,
        "param_asof": f"{asof:%Y-%m-%d %H:%M:%S}",
        "param_context": context,
        "param_horizon": horizon,
        "param_step_s": STEP_S,
    }
    url = CLICKHOUSE + "/?" + urllib.parse.urlencode(params)
    sql = (ROOT / "sql" / "forecast.sql").read_bytes()
    start = time.monotonic()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=sql), timeout=TIMEOUT_S) as response:
            rows = len(response.read().decode().strip().splitlines()) - 1  # minus the header
            return time.monotonic() - start, rows, ""
    except urllib.error.HTTPError as error:
        return time.monotonic() - start, 0, " ".join(error.read().decode().split())[:160]


def main() -> int:
    series = sys.argv[1] if len(sys.argv) > 1 else "KAUB_W"
    asof = datetime.fromisoformat(sys.argv[2] if len(sys.argv) > 2 else "2026-10-08 03:00:00")

    print(f"{series}, asof {asof} UTC, {RUNS} runs per cell, seconds")
    print("context\thorizon\tmedian\tmin\tmax\tnote")
    for context in CONTEXTS:
        for horizon in HORIZONS:
            times, note = [], ""
            for run in range(RUNS):
                seconds, rows, error = forecast(series, asof - timedelta(seconds=STEP_S * run), context, horizon)
                if error:
                    note = f"refused in {seconds:.2f} s: {error}"
                    break
                if rows != horizon:
                    note = f"returned {rows} rows, expected {horizon}"
                    break
                times.append(seconds)
            if times:
                print(f"{context}\t{horizon}\t{statistics.median(times):.2f}\t{min(times):.2f}\t{max(times):.2f}\t{note}")
            else:
                print(f"{context}\t{horizon}\t-\t-\t-\t{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
