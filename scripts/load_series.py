#!/usr/bin/env python3
"""Load the PEGELONLINE history into ClickHouse: the development period, unless told otherwise.

    uv run python -I scripts/load_series.py               # every series on disk
    uv run python -I scripts/load_series.py KAUB_W        # only the ones named
    uv run python -I scripts/load_series.py --held-back   # with the held-back readings

Reads data/history/pegelonline/<SERIES>.json (scripts/pull_pegel_history.py)
and fills hack.points in the ClickHouse on port 8125. Safe to re-run: each
series is dropped and inserted again.

Readings after DEV_END are skipped. They are the backtest's held-back period
(HANDOFF.md, M5). --held-back loads them too, and refuses unless PREREG.md is
in force and committed. Standard library only.
"""
import json
import os
import re
import subprocess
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
    auth = {k: v for k, v in (("X-ClickHouse-User", os.environ.get("CLICKHOUSE_USER")),
                              ("X-ClickHouse-Key", os.environ.get("CLICKHOUSE_PASSWORD"))) if v}
    request = urllib.request.Request(url, data=body, method="POST", headers=auth)
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.read().decode()
    except urllib.error.HTTPError as error:
        raise SystemExit(f"ClickHouse refused: {error.read().decode()[:500]}")


def prereg_commit() -> str:
    """The commit that holds PREREG.md, if the file is in force and unchanged since. Otherwise stop."""
    path = ROOT / "PREREG.md"
    if not path.exists() or "Status: in force" not in path.read_text().splitlines():
        raise SystemExit("REFUSED: PREREG.md is not in force. The held-back readings stay out of the database.")

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(ROOT), *args, "--", "PREREG.md"],
                              capture_output=True, text=True).stdout.strip()

    commit = git("log", "-1", "--format=%h")
    if not commit or git("status", "--porcelain"):
        raise SystemExit("REFUSED: PREREG.md is not committed as it stands.")
    return commit


def main() -> int:
    held_back = "--held-back" in sys.argv[1:]
    if held_back:
        print(f"PREREG.md is in force (commit {prereg_commit()}): loading the held-back readings too.")
    names = [arg for arg in sys.argv[1:] if arg != "--held-back"]
    names = names or sorted(path.stem for path in HISTORY.glob("*_[WQ].json"))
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
            if value is None or (stamp[:10] > DEV_END and not held_back):
                continue
            utc = datetime.fromisoformat(stamp).astimezone(timezone.utc)
            lines.append(f"{name}\t{utc:%Y-%m-%d %H:%M:%S}\t{value}")

        clickhouse(f"ALTER TABLE hack.points DROP PARTITION '{name}'")
        clickhouse("INSERT INTO hack.points FORMAT TSV", "\n".join(lines).encode())
        print(f"{name}: {len(lines)} rows up to {'the end of the file' if held_back else DEV_END} "
              f"in {time.monotonic() - start:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
