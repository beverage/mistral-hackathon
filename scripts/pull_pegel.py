#!/usr/bin/env python3
"""Save the raw PEGELONLINE readings of four Rhine gauges, one new folder per pull.

    uv run python -I scripts/pull_pegel.py

PEGELONLINE (German waterways administration, WSV) serves only the last 31 days
of 15-minute readings. Older readings that were never pulled cannot be fetched
later. Each run writes data/raw/pegelonline/<UTC time>/ with, per gauge:

    <GAUGE>_W.json        water level, cm
    <GAUGE>_Q.json        discharge, m3/s
    <GAUGE>_station.json  station description and reference levels
    manifest.tsv          size, SHA-256, row count, first and last timestamp

The files are the bytes the server sent. The manifest is written last, so a
folder without one is an incomplete pull.

This script reads timestamps to fill the manifest. It never prints or uses a
reading: everything after 15 October 2026 is held back for the backtest
(HANDOFF.md, M5). Standard library only.
"""
import hashlib
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://www.pegelonline.wsv.de/webservices/rest-api/v2"

# Rhine gauges, upstream to downstream. Ids from the API's station list, 3 December 2026.
GAUGES = {
    "MAXAU": "b6c6d5c8-e2d5-4469-8dd8-fa972ef7eaea",  # Rhine km 362.3
    "WORMS": "844a620f-f3b8-4b6b-8e3c-783ae2aa232a",  # Rhine km 443.4
    "MAINZ": "a37a9aa3-45e9-4d90-9df6-109f3a28a5af",  # Rhine km 498.3
    "KAUB": "1d26e504-7f9e-480a-b52c-5932be6549ab",  # Rhine km 546.2
}
SERIES = ("W", "Q")

# The API keeps 31 days. A longer window returns everything it has; P30D leaves
# more than a day behind.
WINDOW = "P35D"
TIMEOUT_S = 60


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=TIMEOUT_S) as response:
        return response.read()


def main() -> int:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%MZ")
    out = Path(__file__).resolve().parent.parent / "data" / "raw" / "pegelonline" / stamp
    out.mkdir(parents=True)  # fails if this minute was already pulled

    manifest = ["file\tbytes\tsha256\trows\tfirst\tlast"]
    for gauge, station_id in GAUGES.items():
        station = f"{API}/stations/{station_id}"
        targets = {f"{gauge}_{s}.json": f"{station}/{s}/measurements.json?start={WINDOW}" for s in SERIES}
        targets[f"{gauge}_station.json"] = f"{station}.json?includeTimeseries=true&includeCharacteristicValues=true"

        for name, url in targets.items():
            body = fetch(url)
            (out / name).write_bytes(body)

            rows, first, last = "", "", ""
            summary = "station description"
            if "/measurements.json" in url:
                stamps = [row["timestamp"] for row in json.loads(body)]
                if not stamps:
                    print(f"ERROR: {name} has no rows", file=sys.stderr)
                    return 1
                rows, first, last = str(len(stamps)), stamps[0], stamps[-1]
                summary = f"{rows} rows  {first} .. {last}"

            digest = hashlib.sha256(body).hexdigest()
            manifest.append(f"{name}\t{len(body)}\t{digest}\t{rows}\t{first}\t{last}")
            print(f"{name:20} {len(body):>8} bytes  {summary}")

    (out / "manifest.tsv").write_text("\n".join(manifest) + "\n")
    print(f"saved to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
