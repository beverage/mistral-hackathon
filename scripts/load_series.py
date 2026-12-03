#!/usr/bin/env python3
"""Load the PEGELONLINE history into ClickHouse, development period only.

    uv run python -I scripts/load_series.py           # every series on disk
    uv run python -I scripts/load_series.py KAUB_W    # only the ones named

Reads data/history/pegelonline/<SERIES>.json (scripts/pull_pegel_history.py)
and fills hack.points in the ClickHouse on port 8125. Safe to re-run: each
series is dropped and inserted again.

Readings after DEV_END are skipped. They are the backtest's held-back period
and stay out of the database until PREREG.md is committed (HANDOFF.md, M5).
Standard library only.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HISTORY = ROOT / "data" / "history" / "pegelonline"
CLICKHOUSE = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8125")

# Last day of the development period, in German local time as the source writes it.
DEV_END = "2026-10-15"


def clickhouse(sql: str, body: bytes | None = None) -> str:
    url = CLICKHOUSE + "/?" + urllib.parse.urlencode({"query": sql})
    request = urllib.request.Request(url, data=body, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.read().decode()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"ClickHouse refused: {error.read().decode()[:500]}")


def main() -> int:
    names = sys.argv[1:] or sorted(path.stem for path in HISTORY.glob("*_[WQ].json"))
    if not names:
        print(f"ERROR: nothing in {HISTORY}. Run scripts/pull_pegel_history.py first.", file=sys.stderr)
        return 1
    for name in names:
        if not re.fullmatch(r"[A-Z]+_[WQ]", name):
            print(f"ERROR: {name} is not a series name like KAUB_W", file=sys.stderr)
            return 2

    for statement in (ROOT / "sql" / "points.sql").read_text().split(";"):
        if statement.strip():
            clickhouse(statement)

    for name in names:
        start = time.monotonic()
        lines = []
        for row in json.loads((HISTORY / f"{name}.json").read_bytes()):
            stamp, value = row["timestamp"], row["value"]
            if stamp[:10] > DEV_END or value is None:
                continue
            utc = datetime.fromisoformat(stamp).astimezone(timezone.utc)
            lines.append(f"{name}\t{utc:%Y-%m-%d %H:%M:%S}\t{value}")

        clickhouse(f"ALTER TABLE hack.points DROP PARTITION '{name}'")
        clickhouse("INSERT INTO hack.points FORMAT TSV", "\n".join(lines).encode())
        print(f"{name}: {len(lines)} rows up to {DEV_END} in {time.monotonic() - start:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
