#!/usr/bin/env python3
"""Download the long PEGELONLINE history of the four Rhine gauges: 15-minute
water level and discharge since 1 January 2000.

    uv run python -I scripts/pull_pegel_history.py --accept-terms

This is PEGELONLINE's own download form (station page, column "Download"),
posted without a browser. The form makes you tick "terms of use read and
accepted"; --accept-terms is that tick. Read them first:
https://pegelonline.wsv.de/gast/nutzungsbedingungen

Writes data/history/pegelonline/ (git-ignored: about 400 MB, and it can be
downloaded again at any time):

    <GAUGE>_<W|Q>.json   [{"timestamp": "...+01:00", "value": ...}, ...]
    <GAUGE>_<W|Q>.txt    the server's note on the series (unit, step, quality)
    manifest.tsv         size, SHA-256, row count, first and last timestamp

The history runs to today, so it includes the backtest's held-back period
(after 15 October 2026). This script reads timestamps only and never prints
or uses a reading. Standard library only.
"""
import argparse
import hashlib
import io
import json
import sys
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import date
from pathlib import Path

SITE = "https://pegelonline.wsv.de"

# Same gauges and ids as scripts/pull_pegel.py.
GAUGES = {
    "MAXAU": "b6c6d5c8-e2d5-4469-8dd8-fa972ef7eaea",
    "WORMS": "844a620f-f3b8-4b6b-8e3c-783ae2aa232a",
    "MAINZ": "a37a9aa3-45e9-4d90-9df6-109f3a28a5af",
    "KAUB": "1d26e504-7f9e-480a-b52c-5932be6549ab",
}
SERIES = ("W", "Q")
START = "2000-01-01"

# The server builds each file on request; the full history takes a while.
TIMEOUT_S = 900


def download_zip(series: str, end: str) -> bytes:
    """One form submission: all gauges, one series. Returns the ZIP's bytes."""
    fields = [("uuid", station_id) for station_id in GAUGES.values()]
    fields += [
        ("parameter", series),
        ("start", START),
        ("end", end),
        ("progressId", str(uuid.uuid4())),
        ("format", "json"),
    ]
    body = urllib.parse.urlencode(fields).encode()
    with urllib.request.urlopen(f"{SITE}/gast/download/prepare", data=body, timeout=TIMEOUT_S) as response:
        download_url = json.loads(response.read())["downloadUrl"]
    with urllib.request.urlopen(SITE + download_url, timeout=TIMEOUT_S) as response:
        return response.read()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--accept-terms", action="store_true", help="you have read and accept PEGELONLINE's terms of use")
    args = parser.parse_args()
    if not args.accept_terms:
        print("Read https://pegelonline.wsv.de/gast/nutzungsbedingungen, then pass --accept-terms.", file=sys.stderr)
        return 2

    out = Path(__file__).resolve().parent.parent / "data" / "history" / "pegelonline"
    out.mkdir(parents=True, exist_ok=True)
    end = date.today().isoformat()

    manifest = ["file\tbytes\tsha256\trows\tfirst\tlast"]
    for series in SERIES:
        print(f"requesting {series} for {', '.join(GAUGES)}, {START} to {end} ...", flush=True)
        archive = zipfile.ZipFile(io.BytesIO(download_zip(series, end)))

        # Members are <folder>/pegelonline-<gauge>-<series>-<dates>.json, with a
        # zeitreiheninformation.txt beside each. Names are matched, never used as paths.
        for gauge in GAUGES:
            wanted = f"pegelonline-{gauge.lower()}-{series}-"
            data_names = [n for n in archive.namelist() if n.rsplit("/", 1)[-1].startswith(wanted) and n.endswith(".json")]
            if len(data_names) != 1:
                print(f"ERROR: expected one file for {gauge} {series}, found {data_names}", file=sys.stderr)
                return 1
            body = archive.read(data_names[0])
            (out / f"{gauge}_{series}.json").write_bytes(body)

            folder = data_names[0].rsplit("/", 1)[0] + "/" if "/" in data_names[0] else ""
            note = folder + "zeitreiheninformation.txt"
            if note in archive.namelist():
                (out / f"{gauge}_{series}.txt").write_bytes(archive.read(note))

            stamps = [row["timestamp"] for row in json.loads(body)]
            if not stamps:
                print(f"ERROR: {gauge} {series} has no rows", file=sys.stderr)
                return 1
            digest = hashlib.sha256(body).hexdigest()
            manifest.append(f"{gauge}_{series}.json\t{len(body)}\t{digest}\t{len(stamps)}\t{stamps[0]}\t{stamps[-1]}")
            print(f"{gauge}_{series}.json {len(body):>10} bytes  {len(stamps):>7} rows  {stamps[0]} .. {stamps[-1]}", flush=True)

    (out / "manifest.tsv").write_text("\n".join(manifest) + "\n")
    print(f"saved to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
