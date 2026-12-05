"""A first test of the Texas idea, on development years only: does a forecast of
ERCOT load see a cold snap coming, and how much does temperature help?

    uv run python -m hack.coldsnap                 # make the forecasts that are missing, then print the tables
    uv run python -m hack.coldsnap --total-only    # the system total only, not the eight zones
    uv run python -m hack.coldsnap --fresh         # drop the stored forecasts first

The window is the freeze of February 2011: a forecast every midnight from
10 January to 9 February, 7 days ahead. It holds two winter records, 2 and
10 February. 2021 is held back and is not in the database (scripts/load_texas.py).

Three ways of forecasting, called arms:

    load_only          Timestral sees the load's own history
    measured_weather   and the temperature, including the 7 days ahead as they were later
                       measured: a perfect weather forecast, so an upper bound
    weather_too_warm   the same, with the days ahead too warm by WARM_DAY1 degrees on the
                       first day and WARM_PER_DAY more each further day: a weather forecast
                       that under-calls the cold by about its usual error

The forecasts are stored one row per step (sql/forecast_steps.sql) in a database
of their own, and SQL scores them. Nothing here is an agent run, so nothing is traced.

This is a look at whether the idea has legs, not the backtest. It has no
pre-registration, and its window was picked knowing a freeze was in it.
"""
import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from hack.clickhouse import run
from hack.forecast import MODEL

SQL = Path(__file__).resolve().parent.parent / "sql"
DATABASE = "hack_coldsnap"

ZONES = ("COAST", "EAST", "FAR_WEST", "NORTH", "NORTH_C", "SOUTHERN", "SOUTH_C", "WEST")
TOTAL = "ERCOT_TOTAL"
FIRST_CUT, LAST_CUT = datetime(2011, 1, 10), datetime(2011, 2, 9)  # one forecast at each midnight, both included
CONTEXT, HORIZON, STEP_S = 4096, 168, 3600  # 171 days of history, 7 days ahead, hourly

# Degrees C. An assumption standing in for the usual error of a temperature forecast, about 1.5 a day
# ahead and 3.5 a week ahead. From memory: replace it with a published figure before anything rests on it.
WARM_DAY1, WARM_PER_DAY = 1.5, 0.33
ARMS = {  # arm -> (uses the weather, warm_day1, warm_per_day)
    "load_only": (False, 0.0, 0.0),
    "measured_weather": (True, 0.0, 0.0),
    "weather_too_warm": (True, WARM_DAY1, WARM_PER_DAY),
}


def sql(text: str, **params) -> str:
    return run(text, {"db": DATABASE, **params}, timeout_s=300)


def forecast(arm: str, series: str, cut: datetime) -> None:
    """Make and store one forecast. The model service takes one call at a time, so a busy answer is tried again."""
    weather, warm_day1, warm_per_day = ARMS[arm]
    params = {"arm": arm, "series": series, "weather": series.replace("ERCOT_", "TEMP_") if weather else "",
              "asof": f"{cut:%Y-%m-%d %H:%M:%S}", "context": CONTEXT, "horizon": HORIZON, "step_s": STEP_S,
              "warm_day1": warm_day1, "warm_per_day": warm_per_day, "model": MODEL}
    for attempt in range(6):
        try:
            sql((SQL / "forecast_weather.sql").read_text(), **params)
            return
        except RuntimeError as error:
            if "429" not in str(error) or attempt == 5:
                raise
            time.sleep(2)


SKILL = """
SELECT
    intDiv(f.step - 1, 24) + 1 AS day_ahead,
    countIf(f.arm = 'load_only') AS hours,
    round(avgIf(abs(a.value - w.value), f.arm = 'load_only')) AS same_hour_last_week,
    round(avgIf(abs(a.value - f.median), f.arm = 'load_only')) AS load_only,
    round(avgIf(abs(a.value - f.median), f.arm = 'measured_weather')) AS measured_weather,
    round(avgIf(abs(a.value - f.median), f.arm = 'weather_too_warm')) AS weather_too_warm,
    round(100 * avgIf(a.value BETWEEN f.q10 AND f.q90, f.arm = 'load_only')) AS in80_load_only,
    round(100 * avgIf(a.value BETWEEN f.q10 AND f.q90, f.arm = 'measured_weather')) AS in80_measured_weather
FROM {db:Identifier}.forecast_steps AS f
INNER JOIN (SELECT ts, value FROM hack.points WHERE series = {series:String}) AS a ON a.ts = f.ts
INNER JOIN (SELECT ts + 604800 AS ts, value FROM hack.points WHERE series = {series:String}) AS w ON w.ts = f.ts
WHERE f.series = {series:String}
GROUP BY day_ahead ORDER BY day_ahead
FORMAT PrettyCompactMonoBlock
"""

ZONE_SKILL = """
SELECT
    intDiv(f.step - 1, 24) + 1 AS day_ahead,
    uniqExact(f.series) AS zones,
    round(100 * avgIf(abs(a.value - w.value) / a.value, f.arm = 'load_only'), 1) AS same_hour_last_week,
    round(100 * avgIf(abs(a.value - f.median) / a.value, f.arm = 'load_only'), 1) AS load_only,
    round(100 * avgIf(abs(a.value - f.median) / a.value, f.arm = 'measured_weather'), 1) AS measured_weather,
    round(100 * avgIf(abs(a.value - f.median) / a.value, f.arm = 'weather_too_warm'), 1) AS weather_too_warm
FROM {db:Identifier}.forecast_steps AS f
INNER JOIN (SELECT series, ts, value FROM hack.points WHERE startsWith(series, 'ERCOT_')) AS a
    ON a.series = f.series AND a.ts = f.ts
INNER JOIN (SELECT series, ts + 604800 AS ts, value FROM hack.points WHERE startsWith(series, 'ERCOT_')) AS w
    ON w.series = f.series AND w.ts = f.ts
WHERE f.series != {series:String}
GROUP BY day_ahead ORDER BY day_ahead
FORMAT PrettyCompactMonoBlock
"""

# For each record day: what each forecast made in the week before said that day's peak would be.
# `record` is the highest winter hour before the forecast was made. A warning is a q90 at or above it.
PEAKS = """
WITH
    daily AS (SELECT toDate(ts) AS day, max(value) AS peak FROM hack.points
              WHERE series = {series:String} AND toMonth(ts) IN (12, 1, 2) GROUP BY day),
    records AS (SELECT day, max(peak) OVER (ORDER BY day ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS record
                FROM daily)
SELECT
    toDate(f.ts) AS day,
    dateDiff('day', toDate(f.asof), toDate(f.ts)) AS days_before,
    round(any(d.peak)) AS actual_peak,
    round(any(r.record)) AS record,
    round(maxIf(f.median, f.arm = 'load_only')) AS load_only,
    round(maxIf(f.q90, f.arm = 'load_only')) AS load_only_q90,
    round(maxIf(f.median, f.arm = 'measured_weather')) AS measured,
    round(maxIf(f.q90, f.arm = 'measured_weather')) AS measured_q90,
    round(maxIf(f.median, f.arm = 'weather_too_warm')) AS too_warm,
    round(maxIf(f.q90, f.arm = 'weather_too_warm')) AS too_warm_q90
FROM {db:Identifier}.forecast_steps AS f
INNER JOIN daily AS d ON d.day = toDate(f.ts)
INNER JOIN records AS r ON r.day = toDate(f.asof)
WHERE f.series = {series:String} AND toDate(f.ts) IN ('2011-02-02', '2011-02-10') AND toHour(f.ts) != 0
GROUP BY day, days_before ORDER BY day, days_before
FORMAT PrettyCompactMonoBlock
"""

# The warning under test: a forecast's q90 for a day's peak is at or above the winter record as it stood
# when the forecast was made. One row of `pairs` is one forecast of one day, made 1 to 6 days before it.
WARNINGS = """
WITH
    daily AS (SELECT toDate(ts) AS day, max(value) AS peak FROM hack.points
              WHERE series = {series:String} AND toMonth(ts) IN (12, 1, 2) GROUP BY day),
    records AS (SELECT day, max(peak) OVER (ORDER BY day ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS record
                FROM daily),
    pairs AS (SELECT f.arm AS arm, max(f.q90) >= any(r.record) AS warned, any(d.peak) >= any(r.record) AS was_record
              FROM {db:Identifier}.forecast_steps AS f
              INNER JOIN daily AS d ON d.day = toDate(f.ts)
              INNER JOIN records AS r ON r.day = toDate(f.asof)
              WHERE f.series = {series:String} AND toHour(f.ts) != 0
                AND dateDiff('day', toDate(f.asof), toDate(f.ts)) BETWEEN 1 AND 6
              GROUP BY arm, toDate(f.ts), f.asof)
SELECT
    arm,
    count() AS forecasts_of_a_day,
    countIf(warned AND was_record) AS warned_record_day,
    countIf(NOT warned AND was_record) AS missed_record_day,
    countIf(warned AND NOT was_record) AS warned_other_day,
    countIf(NOT warned AND NOT was_record) AS quiet_other_day
FROM pairs GROUP BY arm ORDER BY arm
FORMAT PrettyCompactMonoBlock
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Forecast ERCOT load through the February 2011 freeze, three ways.")
    parser.add_argument("--total-only", action="store_true", help="the system total only, not the eight zones")
    parser.add_argument("--fresh", action="store_true", help="drop the stored forecasts first")
    args = parser.parse_args()

    for statement in (SQL / "forecast_steps.sql").read_text().split(";"):
        if statement.strip():
            sql(statement)
    if args.fresh:
        sql("TRUNCATE TABLE {db:Identifier}.forecast_steps")
    done = {tuple(line.split("\t")) for line in sql(
        "SELECT DISTINCT arm, series, toString(asof) FROM {db:Identifier}.forecast_steps FORMAT TSV").splitlines()}

    series = [TOTAL] + ([] if args.total_only else [f"ERCOT_{zone}" for zone in ZONES])
    cuts = [FIRST_CUT + timedelta(days=n) for n in range((LAST_CUT - FIRST_CUT).days + 1)]
    todo = [(arm, name, cut) for cut in cuts for name in series for arm in ARMS
            if (arm, name, f"{cut:%Y-%m-%d %H:%M:%S}") not in done]
    started = time.monotonic()
    for count, (arm, name, cut) in enumerate(todo, 1):
        forecast(arm, name, cut)
        if count % 50 == 0:
            print(f"  {count} of {len(todo)} forecasts, {time.monotonic() - started:.0f} s", file=sys.stderr)
    print(f"{len(todo)} forecasts made in {time.monotonic() - started:.0f} s, {len(done)} were already stored. "
          f"Each: {CONTEXT} hours of history, {HORIZON} hours ahead, {MODEL}.")

    print(f"\n{TOTAL}: mean absolute error in MW by day ahead, and how often the outcome was inside the 80% interval.")
    print(sql(SKILL, series=TOTAL))
    if not args.total_only:
        print("The eight zones: mean absolute error as a percentage of the load, by day ahead.")
        print(sql(ZONE_SKILL, series=TOTAL))
    print(f"{TOTAL} on the two record days: the day's peak in MW as each forecast put it, median and q90.")
    print(sql(PEAKS, series=TOTAL))
    print(f"{TOTAL}: the warning, a q90 for the day's peak at or above the winter record, 1 to 6 days before.")
    print(sql(WARNINGS, series=TOTAL))
    return 0


if __name__ == "__main__":
    sys.exit(main())
