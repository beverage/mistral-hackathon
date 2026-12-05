#!/usr/bin/env python3
"""Load the day-ahead prices into ClickHouse: the development period, unless told otherwise.

    uv run python -I scripts/load_prices.py               # PRICE_DE_LU: France is not used
    uv run python -I scripts/load_prices.py PRICE_FR      # only the ones named
    uv run python -I scripts/load_prices.py --held-back   # with the held-back readings

Reads data/history/prices/<SERIES>.json (scripts/pull_prices.py) and fills
hack.points in the ClickHouse on port 8125 with the series PRICE_FR and
PRICE_DE_LU: EUR/MWh, times in UTC, one reading every 15 minutes. Safe to
re-run: each series is dropped and inserted again. Prints the check on what it
loaded (counts and times only, never a price) and the row count read back
from the table.

Readings after DEV_END are skipped: the same line as PREREG.md draws for the
Rhine. --held-back loads them too, and refuses unless the pre-registration of
the prices backtest (PREREG_FILE) is in force and committed.

Nothing is changed on the way in. Negative prices and spikes are real and stay.
A time the source sent with no price is left out and nothing is put in its
place: it shows in the check as a gap, and sql/forecast.sql needs every
reading, so a gap is to be filled in the open before a forecast spans it.
Standard library only.
"""
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I leaves this folder off the path
from pull_prices import OUT, ZONES, check, parse, table  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CLICKHOUSE = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8125")
AUTH = {k: v for k, v in (("X-ClickHouse-User", os.environ.get("CLICKHOUSE_USER")),  # as hack/clickhouse.py
                          ("X-ClickHouse-Key", os.environ.get("CLICKHOUSE_PASSWORD"))) if v}

# The last reading of the development period: 15 October 2026, 23:45 in Paris and Berlin.
DEV_END = int(datetime(2026, 10, 15, 21, 45, tzinfo=timezone.utc).timestamp())

# The pre-registration of the prices backtest. Alex writes it; until it is in force, --held-back refuses.
PREREG_FILE = "PREREG-PRICES.md"


def clickhouse(sql: str, body: bytes | None = None) -> str:
    url = CLICKHOUSE + "/?" + urllib.parse.urlencode({"query": sql})
    request = urllib.request.Request(url, data=body, method="POST", headers=AUTH)
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.read().decode()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"ClickHouse refused: {error.read().decode()[:500]}")


def prereg_commit() -> str:
    """The commit that holds the prices pre-registration, if it is in force and unchanged since. Otherwise stop."""
    path = ROOT / PREREG_FILE
    if not path.exists() or "Status: in force" not in path.read_text().splitlines():
        raise SystemExit(f"REFUSED: {PREREG_FILE} is not in force. The held-back prices stay out of the database.")

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(ROOT), *args, "--", PREREG_FILE],
                              capture_output=True, text=True).stdout.strip()

    commit = git("log", "-1", "--format=%h")
    if not commit or git("status", "--porcelain"):
        raise SystemExit(f"REFUSED: {PREREG_FILE} is not committed as it stands.")
    return commit


def period(rows: list[tuple[int, float | None]], held_back: bool) -> list[tuple[int, float | None]]:
    """The rows this run may load: up to DEV_END, or all of them."""
    return [(stamp, price) for stamp, price in rows if held_back or stamp <= DEV_END]


def tsv(series: str, rows: list[tuple[int, float | None]]) -> list[str]:
    """Lines for hack.points, times in UTC. A row with no price has no line."""
    return [f"{series}\t{datetime.fromtimestamp(stamp, timezone.utc):%Y-%m-%d %H:%M:%S}\t{price}"
            for stamp, price in rows if price is not None]


def main() -> int:
    held_back = "--held-back" in sys.argv[1:]
    if held_back:
        print(f"{PREREG_FILE} is in force (commit {prereg_commit()}): loading the held-back readings too.")
    names = [arg for arg in sys.argv[1:] if arg != "--held-back"] or ["PRICE_DE_LU"]  # France is cut
    for name in names:
        if name not in ZONES:
            print(f"ERROR: {name} is not one of {', '.join(ZONES)}", file=sys.stderr)
            return 2
        if not (OUT / f"{name}.json").exists():
            print(f"ERROR: no {name}.json in {OUT}. Run scripts/pull_prices.py first.", file=sys.stderr)
            return 1

    for statement in (ROOT / "sql" / "points.sql").read_text().split(";"):
        if statement.strip():
            clickhouse(statement)

    checks = {}
    for name in names:
        start = time.monotonic()
        rows = period(parse((OUT / f"{name}.json").read_bytes()), held_back)
        lines = tsv(name, rows)
        clickhouse(f"ALTER TABLE hack.points DROP PARTITION '{name}'")
        clickhouse("INSERT INTO hack.points FORMAT TSV", "\n".join(lines).encode())
        in_table = int(clickhouse(f"SELECT count() FROM hack.points WHERE series = '{name}'"))
        if in_table != len(lines):
            print(f"ERROR: {name}: sent {len(lines)} rows, the table has {in_table}", file=sys.stderr)
            return 1
        checks[name] = check(rows)
        print(f"{name}: {in_table} rows in hack.points, up to "
              f"{'the end of the file' if held_back else '15 October 2026 21:45 UTC'}, in {time.monotonic() - start:.1f} s")

    print(table(checks))
    for name, result in checks.items():
        if result["gaps"] or result["duplicates"]:
            print(f"WARNING: {name} has {result['gaps']} gaps ({result['missing']} readings missing) and "
                  f"{result['duplicates']} duplicates. Nothing was filled; sql/forecast.sql needs every reading.",
                  file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
