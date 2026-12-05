#!/usr/bin/env python3
"""Load the Texas test data into ClickHouse: ERCOT load and city temperatures, development years only.

    uv run python -I scripts/load_texas.py

Reads data/history/texas/ (scripts/pull_texas.py) and fills hack.points in the
ClickHouse on port 8125. Safe to re-run: each series is dropped and inserted again.

    ERCOT_<ZONE>   hourly load in MW, one series per weather zone
    ERCOT_TOTAL    their sum
    TEMP_<ZONE>    hourly air temperature in degrees C at the zone's city
    TEMP_TOTAL     the zones' temperatures, weighted by each zone's mean load

Readings from HELD_BACK on are left out. 2021 is held back for the backtest,
and nothing reads it before a pre-registration for the Texas idea is in force.
ClickHouse reads the Parquet file itself, so this is standard library only.

The clock: the ERCOT file's timestamps are kept as written. They are Texas
clock time with daylight saving, not UTC, although hack.points names its
column UTC. The hour the clocks skip each March has no reading in the file; it
is filled with the mean of its two neighbours, because the forecast needs every
hour. The temperatures arrive in GMT and are moved by SHIFT_HOURS onto Central
Standard Time. So from March to November they sit an hour behind the load's
clock: mend that before forecasting a summer with them.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXAS = ROOT / "data" / "history" / "texas"
CLICKHOUSE = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8125")

HELD_BACK = "2021-01-01 00:00:00"  # the first reading that stays out
SHIFT_HOURS = -6  # GMT to Central Standard Time
ZONES = ("COAST", "EAST", "FAR_WEST", "NORTH", "NORTH_C", "SOUTHERN", "SOUTH_C", "WEST")


def clickhouse(sql: str, body: bytes | None = None) -> str:
    url = CLICKHOUSE + "/?" + urllib.parse.urlencode({"query": sql})
    request = urllib.request.Request(url, data=body, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.read().decode()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"ClickHouse refused: {error.read().decode()[:500]}")


def replace(series: list[str], insert: str, body: bytes | None = None) -> None:
    """Drop the named series and run one INSERT that fills them again."""
    for name in series:
        clickhouse(f"ALTER TABLE hack.points DROP PARTITION '{name}'")
    clickhouse(insert, body)


def main() -> int:
    parquet = TEXAS / "ercot" / "0000.parquet"
    if not parquet.exists():
        print(f"ERROR: nothing in {TEXAS}. Run scripts/pull_texas.py first.", file=sys.stderr)
        return 1
    for statement in (ROOT / "sql" / "points.sql").read_text().split(";"):
        if statement.strip():
            clickhouse(statement)
    start = time.monotonic()

    # One row of the file is one zone, with its timestamps and loads as two arrays.
    replace([f"ERCOT_{zone}" for zone in ZONES], f"""
        INSERT INTO hack.points
        SELECT concat('ERCOT_', id), ts, value
        FROM input('id String, timestamp Array(DateTime64(3)), target Array(Float64)')
        ARRAY JOIN
            timestamp AS ts,
            arrayMap((x, i) -> if(isNaN(x), (target[i - 1] + target[i + 1]) / 2, x),
                     target, arrayEnumerate(target)) AS value
        WHERE ts < '{HELD_BACK}'
        FORMAT Parquet""", parquet.read_bytes())
    replace(["ERCOT_TOTAL"], """
        INSERT INTO hack.points
        SELECT 'ERCOT_TOTAL', ts, sum(value) FROM hack.points
        WHERE startsWith(series, 'ERCOT_') AND series != 'ERCOT_TOTAL'
        GROUP BY ts HAVING count() = 8""")

    for zone in ZONES:
        hourly = json.loads((TEXAS / "openmeteo" / f"{zone}.json").read_bytes())["hourly"]
        lines = []
        for stamp, value in zip(hourly["time"], hourly["temperature_2m"]):
            local = datetime.fromisoformat(stamp) + timedelta(hours=SHIFT_HOURS)
            if value is not None and f"{local:%Y-%m-%d %H:%M:%S}" < HELD_BACK:
                lines.append(f"TEMP_{zone}\t{local:%Y-%m-%d %H:%M:%S}\t{value}")
        replace([f"TEMP_{zone}"], "INSERT INTO hack.points FORMAT TSV", "\n".join(lines).encode())
    replace(["TEMP_TOTAL"], """
        INSERT INTO hack.points
        SELECT 'TEMP_TOTAL', ts, sum(value * weight) / sum(weight)
        FROM hack.points AS temperature
        INNER JOIN (SELECT replaceOne(series, 'ERCOT_', 'TEMP_') AS city, avg(value) AS weight
                    FROM hack.points WHERE startsWith(series, 'ERCOT_') AND series != 'ERCOT_TOTAL'
                    GROUP BY city) AS weights ON temperature.series = weights.city
        GROUP BY ts HAVING count() = 8""")

    print(clickhouse("SELECT series, count() AS readings, min(ts) AS first, max(ts) AS last FROM hack.points "
                     "WHERE startsWith(series, 'ERCOT_') OR startsWith(series, 'TEMP_') "
                     "GROUP BY series ORDER BY series FORMAT PrettyCompactMonoBlock"))
    missing = int(clickhouse("SELECT countIf(isNaN(value)) FROM hack.points "
                             "WHERE startsWith(series, 'ERCOT_') OR startsWith(series, 'TEMP_')"))
    print(f"Loaded up to {HELD_BACK}, which is left out, in {time.monotonic() - start:.1f} s")
    if missing:
        print(f"ERROR: {missing} readings are not numbers. A forecast over them fails.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
