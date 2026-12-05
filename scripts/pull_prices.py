#!/usr/bin/env python3
"""Download the day-ahead electricity prices of France and Germany-Luxembourg:
one price every 15 minutes, in EUR/MWh, since 1 October 2025.

    uv run python -I scripts/pull_prices.py
    uv run python -I scripts/pull_prices.py --check    # the check on what is on disk; no download

Source: Energy-Charts (Fraunhofer ISE), https://api.energy-charts.info/price,
no key. The data is CC BY 4.0, Bundesnetzagentur | SMARD.de: name them where
the prices are shown.

The day-ahead auction moved from hourly to 15-minute products with delivery
day 1 October 2025. In both zones the first 900 s step is at 30 September 2025
22:00 UTC, which is midnight in Paris and Berlin (found on 5 December 2026);
before it the step is 3600 s. START is that day, so each series has one step.
One request answers the whole range (14 months, 0.7 MB), so nothing is asked
in pieces. The server allows a few requests a minute and says how long to
wait; the wait is honoured.

Writes data/history/prices/ (git-ignored: it can be downloaded again at any
time):

    PRICE_FR.json      the answer as the server sent it: the arrays
    PRICE_DE_LU.json   unix_seconds and price, of equal length
    manifest.tsv       size, SHA-256, row count, first and last time (UTC)

Then prints the check on each file: readings that have a price, the first and
the last of them, gaps (a step other than 900 s between them), the readings
missing in those gaps, duplicate times, and nulls (times sent with no price).

The download runs to today, and to tomorrow once the auction has cleared at
about 13:00, so it includes the held-back period (after 15 October 2026).
This script prints counts and times only, never a price. Standard library only.
"""
import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

API = "https://api.energy-charts.info/price"
OUT = Path(__file__).resolve().parent.parent / "data" / "history" / "prices"

# The series' name in hack.points, and the bidding zone the API knows it by.
ZONES = {"PRICE_FR": "FR", "PRICE_DE_LU": "DE-LU"}

# The first delivery day with 15-minute prices. The API reads a date as a day in Central European time.
START = "2025-10-01"
STEP_S = 900
TRIES = 5


def download(zone: str, end: str) -> bytes:
    """One request: one zone, START to `end`. When the server says 429 it waits as long as it is told to."""
    url = f"{API}?bzn={zone}&start={START}&end={end}"
    for _ in range(TRIES):
        try:
            with urllib.request.urlopen(url, timeout=300) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code != 429:
                raise
            wait = int(error.headers.get("Retry-After", "30")) + 1
            print(f"  too many requests: waiting {wait} s as the server asks ...", flush=True)
            time.sleep(wait)
    raise SystemExit(f"ERROR: {zone}: the server still says 429 after {TRIES} tries")


def parse(body: bytes) -> list[tuple[int, float | None]]:
    """The server's answer as (unix seconds, price) pairs, in the order sent. A price can be null."""
    answer = json.loads(body)
    stamps, prices = answer["unix_seconds"], answer["price"]
    if len(stamps) != len(prices):
        raise ValueError(f"{len(stamps)} times and {len(prices)} prices")
    if answer.get("unit") != "EUR / MWh":
        raise ValueError(f"the unit is {answer.get('unit')!r}, not EUR / MWh")
    return list(zip(stamps, prices))


def utc(stamp: int) -> str:
    return f"{datetime.fromtimestamp(stamp, timezone.utc):%Y-%m-%d %H:%M}"


def check(rows: list[tuple[int, float | None]]) -> dict:
    """How clean a series is, in counts and times only.

    A null is a time sent with no price. It cannot be loaded, so it also shows as a gap: gaps are counted
    between the readings that have a price, which are the ones the forecast query gets.
    """
    priced = [stamp for stamp, price in rows if price is not None]
    distinct = sorted(set(priced))
    steps = [later - earlier for earlier, later in zip(distinct, distinct[1:])]
    return {
        "readings": len(priced),
        "first (UTC)": utc(distinct[0]) if distinct else "-",
        "last (UTC)": utc(distinct[-1]) if distinct else "-",
        "gaps": sum(step != STEP_S for step in steps),
        "missing": sum(step // STEP_S - 1 for step in steps if step > STEP_S),
        "duplicates": len(priced) - len(distinct),
        "nulls": len(rows) - len(priced),
    }


def table(checks: dict[str, dict]) -> str:
    """The checks as a Markdown table, one line per series: it goes into the pull request as printed."""
    columns = list(next(iter(checks.values())))
    lines = ["| series | " + " | ".join(columns) + " |", "| --- |" + " --- |" * len(columns)]
    lines += [f"| {series} | " + " | ".join(str(result[column]) for column in columns) + " |"
              for series, result in checks.items()]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="print the check on what is on disk; download nothing")
    args = parser.parse_args()

    if not args.check:
        OUT.mkdir(parents=True, exist_ok=True)
        end = (date.today() + timedelta(days=1)).isoformat()
        manifest = ["file\tbytes\tsha256\trows\tfirst\tlast"]
        for series, zone in ZONES.items():
            print(f"requesting {zone}, {START} to {end} ...", flush=True)
            body = download(zone, end)
            stamps = [stamp for stamp, _ in parse(body)]
            if not stamps:
                print(f"ERROR: {zone} has no rows", file=sys.stderr)
                return 1
            (OUT / f"{series}.json").write_bytes(body)
            digest = hashlib.sha256(body).hexdigest()
            manifest.append(f"{series}.json\t{len(body)}\t{digest}\t{len(stamps)}\t{utc(stamps[0])}\t{utc(stamps[-1])}")
            print(f"{series}.json {len(body):>8} bytes  {len(stamps):>6} rows  {utc(stamps[0])} .. {utc(stamps[-1])} UTC",
                  flush=True)
        (OUT / "manifest.tsv").write_text("\n".join(manifest) + "\n")
        print(f"saved to {OUT}")

    missing = [series for series in ZONES if not (OUT / f"{series}.json").exists()]
    if missing:
        print(f"ERROR: no {', '.join(missing)} in {OUT}. Run this script without --check first.", file=sys.stderr)
        return 1
    print(table({series: check(parse((OUT / f"{series}.json").read_bytes())) for series in ZONES}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
