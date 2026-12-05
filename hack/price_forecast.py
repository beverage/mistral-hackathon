"""The day-ahead price forecast: one Timestral forecast per delivery day, stored in hack.forecast_steps.

    uv run python -m hack.price_forecast --day 2026-10-15    # make it if missing, print its steps

A delivery day is a local day in Europe/Berlin. Its forecast is made from the prices up to the last
quarter-hour of the day before (`asof`), and runs one step per quarter-hour of the day: 96 steps, or 92
and 100 on the days the clocks change. Step 1 is the first quarter-hour, `ts = asof + step * 900 s`.

The forecasts are kept in `hack`, whatever HACK_DB says: they are shared data that verticals 2, 3 and 4
read, not a run's own proposals. The tests point DATABASE at their scratch database.
"""
import argparse
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from hack.clickhouse import rows, run
from hack.forecast import MODEL

SQL = Path(__file__).resolve().parent.parent / "sql"
BERLIN = ZoneInfo("Europe/Berlin")
DATABASE = "hack"
CONTEXT, STEP_S = 4096, 900  # about 42 days of quarter-hours; one price every 15 minutes
ARMS = {"prices_only": ""}  # arm -> the weather series it is shown; "with_weather" comes later


def _utc_midnight(day: date) -> datetime:
    """UTC, no zone: local midnight at the start of `day` in Europe/Berlin."""
    local = datetime(day.year, day.month, day.day, tzinfo=BERLIN)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def asof_for(day: date) -> datetime:
    """UTC, no zone: the last quarter-hour of the day before `day` in Europe/Berlin."""
    return _utc_midnight(day) - timedelta(seconds=STEP_S)


def quarter_hours(day: date) -> int:
    """96, or 92 and 100 on the days the clocks change."""
    return int((_utc_midnight(day + timedelta(days=1)) - _utc_midnight(day)).total_seconds()) // STEP_S


def _sql(text: str, timeout_s: int = 30, **params) -> str:
    return run(text, {"db": DATABASE, **params}, timeout_s=timeout_s)


def _make(day: date, series: str, arm: str) -> None:
    """Make and store one forecast: one model call. The model service takes one call at a time, so a busy
    answer (429) is tried again, as hack/coldsnap.py does."""
    params = {"arm": arm, "series": series, "weather": ARMS[arm], "asof": f"{asof_for(day):%Y-%m-%d %H:%M:%S}",
              "context": CONTEXT, "horizon": quarter_hours(day), "step_s": STEP_S,
              "warm_day1": 0, "warm_per_day": 0, "model": MODEL}
    for attempt in range(6):
        try:
            _sql((SQL / "forecast_weather.sql").read_text(), timeout_s=200, **params)
            return
        except RuntimeError as error:
            if "429" not in str(error) or attempt == 5:
                raise
            time.sleep(2)


def _stored(day: date, series: str, arm: str) -> list[dict]:
    return rows("SELECT step, toString(ts) AS ts, median, q10, q90, q01, q99 FROM {db:Identifier}.forecast_steps "
                "WHERE arm = {arm:String} AND series = {series:String} AND asof = {asof:DateTime('UTC')} "
                "ORDER BY step", {"db": DATABASE, "arm": arm, "series": series,
                                  "asof": f"{asof_for(day):%Y-%m-%d %H:%M:%S}"})


def steps_for(day: date, series: str = "PRICE_DE_LU", arm: str = "prices_only") -> list[dict]:
    """[{"step", "ts", "median", "q10", "q90", "q01", "q99"}] for delivery day `day`; ts is a UTC datetime
    without a zone. Makes and stores the forecast if it is not there yet."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}: one of {sorted(ARMS)}")
    if not series.startswith("PRICE_"):
        raise ValueError(f"{series!r} is not a price series")
    for statement in (SQL / "forecast_steps.sql").read_text().split(";"):
        if statement.strip():
            _sql(statement)
    found = _stored(day, series, arm)
    if not found:
        # shortcut: two callers at once can both find nothing and both store; fine for one person at a time.
        _make(day, series, arm)
        found = _stored(day, series, arm)
    if len(found) != quarter_hours(day):
        raise RuntimeError(f"{series} {arm} {day}: {len(found)} steps stored, {quarter_hours(day)} expected")
    return [{"step": int(r["step"]), "ts": datetime.fromisoformat(r["ts"]),
             **{k: float(r[k]) for k in ("median", "q10", "q90", "q01", "q99")}} for r in found]


def main() -> int:
    parser = argparse.ArgumentParser(description="Make, store and print one day-ahead price forecast.")
    parser.add_argument("--day", type=date.fromisoformat, required=True, help="delivery day, Europe/Berlin")
    parser.add_argument("--series", default="PRICE_DE_LU")
    args = parser.parse_args()
    started = time.monotonic()
    steps = steps_for(args.day, args.series)
    print(f"{args.series} {args.day}: {len(steps)} steps from asof {asof_for(args.day)} UTC, "
          f"{time.monotonic() - started:.0f} s")
    for s in steps:
        print(f"{s['step']:>3} {s['ts']}  {s['median']:>8.1f}  [{s['q10']:.1f}, {s['q90']:.1f}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
