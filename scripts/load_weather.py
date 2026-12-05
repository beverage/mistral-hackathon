#!/usr/bin/env python3
"""Load the weather of scripts/pull_weather.py into hack.points: nine series WX_<CITY>_<TEMP|WIND|SOLAR>,
times in UTC, one value every 15 minutes, up to the end of the development period.

    uv run python -I scripts/load_weather.py
    uv run python -I scripts/load_weather.py --held-back   # to the end of the file, once PREREG-PRICES is in force

Safe to re-run: each series is dropped and inserted again. A time with no value is left out and counted.
Standard library only.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I leaves this folder off the path
from load_prices import DEV_END, ROOT, clickhouse, prereg_commit  # noqa: E402
from pull_weather import CITIES, OUT, VARIABLES  # noqa: E402

LAST = datetime.fromtimestamp(DEV_END, timezone.utc).strftime("%Y-%m-%dT%H:%M")  # the same line as the prices


def main() -> int:
    last = "9999" if "--held-back" in sys.argv[1:] and prereg_commit() else LAST
    for statement in (ROOT / "sql" / "points.sql").read_text().split(";"):
        if statement.strip():
            clickhouse(statement)
    for city in CITIES:
        answer = json.loads((OUT / f"{city}.json").read_text())["minutely_15"]
        for suffix, variable in VARIABLES.items():
            name = f"WX_{city}_{suffix}"
            pairs = [(t, v) for t, v in zip(answer["time"], answer[variable]) if t <= last]
            lines = [f"{name}\t{t.replace('T', ' ')}:00\t{v}" for t, v in pairs if v is not None]
            clickhouse(f"ALTER TABLE hack.points DROP PARTITION '{name}'")
            clickhouse("INSERT INTO hack.points FORMAT TSV", "\n".join(lines).encode())
            in_table = int(clickhouse(f"SELECT count() FROM hack.points WHERE series = '{name}'"))
            if in_table != len(lines):
                print(f"ERROR: {name}: sent {len(lines)} rows, the table has {in_table}", file=sys.stderr)
                return 1
            print(f"{name}: {in_table} rows, {pairs[0][0]} to {pairs[-1][0]} UTC, "
                  f"{len(pairs) - len(lines)} times with no value")
    return 0


if __name__ == "__main__":
    sys.exit(main())
