#!/usr/bin/env python3
"""Download the public data for the Texas test: ERCOT load and city temperatures.

    uv run python -I scripts/pull_texas.py

Writes data/history/texas/ (git-ignored; it can be downloaded again at any time):

    ercot/0000.parquet       hourly load in MW for the 8 ERCOT weather zones, 2004 to August 2021.
                             The hosts' `ercot` table at its public source: Hugging Face,
                             autogluon/chronos_datasets. About 15 MB.
    openmeteo/<ZONE>.json    hourly air temperature in degrees C at one city per zone, in GMT, from
                             Open-Meteo's historical API (ERA5 reanalysis). About 3 MB each.
    manifest.tsv             size and SHA-256 of every file

2021 is held back for the backtest. The temperatures are asked for up to LAST
only, so no 2021 temperature is downloaded. The ERCOT file holds 2021 too:
this script never opens it, and scripts/load_texas.py leaves 2021 out.

Open-Meteo needs no key and is free for non-commercial use. These temperatures
are what was measured, not what was forecast at the time: see hack/coldsnap.py.
Standard library only.
"""
import hashlib
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "history" / "texas"

ERCOT_URL = ("https://huggingface.co/datasets/autogluon/chronos_datasets/resolve/"
             "refs%2Fconvert%2Fparquet/ercot/train/0000.parquet")
OPENMETEO = "https://archive-api.open-meteo.com/v1/archive"
FIRST, LAST = "2004-01-01", "2020-12-31"  # LAST is the last development day

# One city per ERCOT weather zone: (city, latitude, longitude). The zone names are the ids in the ERCOT file.
CITIES = {
    "COAST": ("Houston", 29.76, -95.37),
    "EAST": ("Tyler", 32.35, -95.30),
    "FAR_WEST": ("Midland", 32.00, -102.08),
    "NORTH": ("Wichita Falls", 33.91, -98.49),
    "NORTH_C": ("Dallas", 32.78, -96.80),
    "SOUTHERN": ("Corpus Christi", 27.80, -97.40),
    "SOUTH_C": ("San Antonio", 29.42, -98.49),
    "WEST": ("Abilene", 32.45, -99.73),
}


def fetch(url: str, path: Path) -> str:
    """Save `url` to `path` and return one manifest line."""
    request = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
    with urllib.request.urlopen(request, timeout=300) as response:
        body = response.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    print(f"{path.relative_to(ROOT)}: {len(body):,} bytes")
    return f"{path.relative_to(OUT)}\t{len(body)}\t{hashlib.sha256(body).hexdigest()}"


def main() -> int:
    manifest = [fetch(ERCOT_URL, OUT / "ercot" / "0000.parquet")]
    for zone, (city, latitude, longitude) in CITIES.items():
        query = urllib.parse.urlencode({"latitude": latitude, "longitude": longitude, "start_date": FIRST,
                                        "end_date": LAST, "hourly": "temperature_2m", "timezone": "GMT"})
        manifest.append(fetch(f"{OPENMETEO}?{query}", OUT / "openmeteo" / f"{zone}.json"))
    (OUT / "manifest.tsv").write_text("file\tbytes\tsha256\n" + "\n".join(manifest) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
