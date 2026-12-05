#!/usr/bin/env python3
"""Download the weather the German prices are forecast with: temperature, wind speed at 100 m and solar
radiation, for Hamburg, Berlin and Munich, one value every 15 minutes, as forecast the day before.

    uv run python -I scripts/pull_weather.py

Source: Open-Meteo's Previous Runs API, https://previous-runs-api.open-meteo.com, no key, CC BY 4.0
(name Open-Meteo where it is shown). The `_previous_day1` variables are the value at each time as the model
run of the day before forecast it, not as measured. A measured value would be a perfect weather forecast and
flatter the result (open question in docs/spec/verticals/1-data-and-forecast.md, answered by this choice).

Writes data/history/weather/<CITY>.json, the answer as the server sent it, one request per city from START
to today. scripts/load_weather.py loads it. Prints counts and times only. Standard library only.
"""
import json
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

API = "https://previous-runs-api.open-meteo.com/v1/forecast"
OUT = Path(__file__).resolve().parent.parent / "data" / "history" / "weather"
CITIES = {"HAMBURG": (53.55, 9.99), "BERLIN": (52.52, 13.41), "MUNICH": (48.14, 11.58)}
# The series' suffix in hack.points, and the Open-Meteo variable.
VARIABLES = {"TEMP": "temperature_2m_previous_day1", "WIND": "wind_speed_100m_previous_day1",
             "SOLAR": "shortwave_radiation_previous_day1"}
START = "2025-09-25"  # a few days before the first 15-minute price, 30 September 2025 22:00 UTC


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for city, (latitude, longitude) in CITIES.items():
        query = urllib.parse.urlencode({"latitude": latitude, "longitude": longitude, "timezone": "GMT",
                                        "minutely_15": ",".join(VARIABLES.values()),
                                        "start_date": START, "end_date": f"{date.today()}"})
        with urllib.request.urlopen(f"{API}?{query}", timeout=300) as response:
            body = response.read()
        times = json.loads(body)["minutely_15"]["time"]
        (OUT / f"{city}.json").write_bytes(body)
        print(f"{city}: {len(times)} times, {times[0]} to {times[-1]} UTC, {len(body) // 1024} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
