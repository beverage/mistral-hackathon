#!/usr/bin/env python3
"""Load the hourly day-ahead prices of Germany-Luxembourg before the 15-minute ones: series PRICE_DE_LU_HOURLY,
from delivery day 1 October 2018 (the first of the DE-LU zone), one price an hour, UTC. To 30 September 2025 it
is the hourly auction price; after, the mean of the four quarter-hours of PRICE_DE_LU, whatever is loaded.

    uv run python -I scripts/load_price_history.py

A series of its own, not PRICE_DE_LU: before 1 October 2025 the auction cleared one price an hour, and copying it
into four quarter-hours would make up readings. Nothing forecasts, scores or backtests this series: it is the long
view (seasons, the 2022 crisis, negative prices) for the chat and the pitch. None of it is after 15 October 2026,
so PREREG-PRICES.md is not touched.

Source as scripts/pull_prices.py: Energy-Charts, CC BY 4.0, Bundesnetzagentur | SMARD.de. Writes the answer to
data/history/prices/PRICE_DE_LU_HOURLY.json, then reloads the series (drop the partition, insert). Prints counts
and times only. Standard library only.
"""
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I leaves this folder off the path
from load_prices import ROOT, clickhouse, tsv  # noqa: E402
from pull_prices import API, OUT, parse  # noqa: E402

NAME = "PRICE_DE_LU_HOURLY"
URL = f"{API}?bzn=DE-LU&start=2018-10-01&end=2025-09-30"


def main() -> int:
    with urllib.request.urlopen(URL, timeout=300) as response:
        body = response.read()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{NAME}.json").write_bytes(body)
    rows = parse(body)
    steps = {b - a for (a, _), (b, _) in zip(rows, rows[1:])}
    assert steps == {3600}, f"expected one price an hour, found steps {sorted(steps)}"

    for statement in (ROOT / "sql" / "points.sql").read_text().split(";"):
        if statement.strip():
            clickhouse(statement)
    lines = tsv(NAME, rows)
    clickhouse(f"ALTER TABLE hack.points DROP PARTITION '{NAME}'")
    clickhouse("INSERT INTO hack.points FORMAT TSV", "\n".join(lines).encode())
    in_table = int(clickhouse(f"SELECT count() FROM hack.points WHERE series = '{NAME}'"))
    if in_table != len(lines):
        print(f"ERROR: {NAME}: sent {len(lines)} rows, the table has {in_table}", file=sys.stderr)
        return 1
    first, last = (datetime.fromtimestamp(rows[i][0], timezone.utc) for i in (0, -1))
    print(f"{NAME}: {in_table} rows in hack.points, {first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M} UTC, "
          f"{len(rows) - len(lines)} hours with no price")

    # From 1 October 2025 on, each hour is the mean of its four quarter-hours of PRICE_DE_LU, as loaded.
    clickhouse(f"INSERT INTO hack.points SELECT '{NAME}', toStartOfHour(ts) AS hour, avg(value) FROM hack.points "
               f"WHERE series = 'PRICE_DE_LU' AND ts > '{last:%Y-%m-%d %H:%M:%S}' GROUP BY hour HAVING count() = 4")
    print(f"{NAME}: {clickhouse(f'SELECT count(), max(ts) FROM hack.points WHERE series = {NAME!r}').strip()} "
          "rows and last hour, with the means of PRICE_DE_LU's quarter-hours")
    return 0


if __name__ == "__main__":
    sys.exit(main())
