"""The day-ahead price forecast: one Timestral forecast per delivery day, stored in hack.forecast_steps.

    uv run python -m hack.price_forecast --day 2026-10-15    # make it if missing, print its steps
    uv run python -m hack.price_forecast --days 60           # the last 60 development days, then the error table

A delivery day is a local day in Europe/Berlin. Its forecast is made from the prices up to the last
quarter-hour of the day before (`asof`), and runs one step per quarter-hour of the day: 96 steps, or 92
and 100 on the days the clocks change. Step 1 is the first quarter-hour, `ts = asof + step * 900 s`.

The forecasts are kept in `hack`, whatever HACK_DB says: they are shared data that verticals 2, 3 and 4
read, not a run's own proposals. The tests point DATABASE at their scratch database.
"""
import argparse
import json
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from hack.clickhouse import rows, run
from hack.forecast import MODEL

SQL = Path(__file__).resolve().parent.parent / "sql"
BERLIN = ZoneInfo("Europe/Berlin")
DATABASE = "hack"
CONTEXT, STEP_S = 4096, 900  # about 42 days of quarter-hours; one price every 15 minutes
# arm -> the weather series forecast_weather.sql is shown; None: made outside ClickHouse, stored by --load-local
ARMS = {"prices_only": "", "with_weather": None}
LAST_DEVELOPMENT_DAY = date(2026, 10, 15)  # later days are held back until PREREG-PRICES.md is in force
PREREG_PRICES = SQL.parent / "PREREG-PRICES.md"
LEVELS = (("q10", 0.1), ("median", 0.5), ("q90", 0.9))
BASELINES = ("yesterday", "week_before")  # the price at the same local time on D-1 and on D-7


def held_back_open() -> bool:
    """True once PREREG-PRICES.md is in force: days after LAST_DEVELOPMENT_DAY may then be stored and scored."""
    return PREREG_PRICES.exists() and "Status: in force" in PREREG_PRICES.read_text().splitlines()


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
    if ARMS[arm] is None:
        raise RuntimeError(f"{series} {arm} {day}: not stored. This arm is made on a laptop: run "
                           f"scripts/local_timestral_weather.py, then --load-local <its folder> --arm {arm}")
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


def quarter_hour_rows(series: str, first: date, last: date, arm: str = "prices_only",
                      points_db: str = "hack") -> list[dict]:
    """One row per forecast quarter-hour of the delivery days first..last: price, quantiles and baselines."""
    return rows((SQL / "forecast_prices_error.sql").read_text(),
                {"db": DATABASE, "points_db": points_db, "arm": arm, "series": series,
                 "first": f"{first:%Y-%m-%d}", "last": f"{last:%Y-%m-%d}"})


def score(series: str, found: list[dict]) -> dict:
    """The error table of PREREG-PRICES.md section 5 for one series: means over every quarter-hour, in EUR/MWh,
    and for each baseline Timestral's difference in mean absolute error with its 90% block-bootstrap interval."""
    from hack.backtest import SEED, interval, pinball, verdict  # here, not at the top: hack.tools imports this module

    by_day = defaultdict(list)
    for r in found:
        price = r["price"]
        by_day[r["day"]].append({
            "timestral": abs(price - r["median"]),
            **{name: abs(price - r[name]) for name in BASELINES},
            "pinball_timestral": sum(pinball(price, r[q], level) for q, level in LEVELS) / len(LEVELS),
            **{f"pinball_{name}": sum(pinball(price, r[name], level) for _, level in LEVELS) / len(LEVELS)
               for name in BASELINES},
            "in80": r["q10"] <= price <= r["q90"],
            "in98": r["q01"] <= price <= r["q99"],
        })
    days = sorted(by_day)
    every = [m for day in days for m in by_day[day]]
    line = {"series": series, "days": len(days), "quarter_hours": len(every)}
    if not every:
        return line
    for name in every[0]:
        line[name] = sum(m[name] for m in every) / len(every)
    for name in BASELINES:
        low, high = interval([[m["timestral"] - m[name] for m in by_day[day]] for day in days],
                             f"{SEED}-{series}-{name}")
        line[f"against_{name}"] = {"difference": line["timestral"] - line[name], "low": low, "high": high,
                                   "verdict": verdict(low, high)}
    return line


def against_arm(series: str, found: list[dict], other: list[dict], other_arm: str) -> dict:
    """The difference in mean absolute error between two arms on the quarter-hours both have, with its 90%
    block-bootstrap interval: negative when `found` is closer to the price."""
    from hack.backtest import SEED, interval, verdict

    theirs = {r["ts"]: abs(r["price"] - r["median"]) for r in other}
    by_day = defaultdict(list)
    for r in found:
        if r["ts"] in theirs:
            by_day[r["day"]].append((abs(r["price"] - r["median"]), theirs[r["ts"]]))
    days = sorted(by_day)
    every = [pair for day in days for pair in by_day[day]]
    if not every:
        return {"arm": other_arm, "quarter_hours": 0}
    mine, other_mae = (sum(p[n] for p in every) / len(every) for n in (0, 1))
    low, high = interval([[a - b for a, b in by_day[day]] for day in days], f"{SEED}-{series}-{other_arm}")
    return {"arm": other_arm, "quarter_hours": len(every), "mae": mine, "other_mae": other_mae,
            "difference": mine - other_mae, "low": low, "high": high, "verdict": verdict(low, high)}


def show(line: dict, first: date, last: date) -> str:
    """The table as text, for docs/forecast-prices-dev.txt."""
    if not line["quarter_hours"]:
        return f"{line['series']} {first} to {last}: no forecast to score"
    text = [f"{line['series']}, delivery days {first} to {last}: {line['days']} days, "
            f"{line['quarter_hours']} quarter-hours. EUR/MWh.",
            f"  mean absolute error   Timestral median {line['timestral']:8.2f}   "
            f"same quarter-hour yesterday {line['yesterday']:8.2f}   a week before {line['week_before']:8.2f}",
            f"  pinball (0.1/0.5/0.9) Timestral        {line['pinball_timestral']:8.2f}   "
            f"same quarter-hour yesterday {line['pinball_yesterday']:8.2f}   "
            f"a week before {line['pinball_week_before']:8.2f}",
            f"  inside q10-q90 {100 * line['in80']:.1f}% (80% expected), "
            f"inside q01-q99 {100 * line['in98']:.1f}% (98% expected)"]
    for name, label in (("yesterday", "same quarter-hour yesterday"), ("week_before", "a week before")):
        a = line[f"against_{name}"]
        text.append(f"  Timestral minus {label}: {a['difference']:+.2f}, 90% interval "
                    f"[{a['low']:+.2f}, {a['high']:+.2f}]: {a['verdict']}")
    return "\n".join(text)


def load_local(folder: Path, series: str = "PRICE_DE_LU", model: str = "timestral-209m-local",
               arm: str = "prices_only") -> int:
    """Store forecasts made outside ClickHouse (scripts/local_timestral.py, or scripts/local_timestral_weather.py
    for arm with_weather: one <day>.json per delivery day, [{"step", "ts", "median", "q10", "q90", "q01", "q99"}]),
    for a ClickHouse without aiForecast. Days already stored are skipped. Returns the number of days stored."""
    if arm not in ARMS:
        raise SystemExit(f"unknown arm {arm!r}: one of {sorted(ARMS)}")
    for statement in (SQL / "forecast_steps.sql").read_text().split(";"):
        if statement.strip():
            _sql(statement)
    stored = 0
    for path in sorted(folder.glob("*.json")):
        day = date.fromisoformat(path.stem)
        if day > LAST_DEVELOPMENT_DAY and not held_back_open():
            raise SystemExit(f"{path}: {day} is held back: PREREG-PRICES.md is not in force")
        if _stored(day, series, arm):
            continue
        asof, steps = asof_for(day), json.loads(path.read_text())
        if [s["step"] for s in steps] != list(range(1, quarter_hours(day) + 1)) or any(
                datetime.fromisoformat(s["ts"]) != asof + timedelta(seconds=STEP_S * s["step"]) for s in steps):
            raise SystemExit(f"{path}: steps do not match the {quarter_hours(day)} quarter-hours of {day}")
        rows = [{"arm": arm, "series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "model": model,
                 **{k: s[k] for k in ("step", "ts", "median", "q10", "q90", "q01", "q99")}} for s in steps]
        run("INSERT INTO {db:Identifier}.forecast_steps FORMAT JSONEachRow", {"db": DATABASE},
            data="\n".join(json.dumps(r) for r in rows).encode(), timeout_s=60)
        stored += 1
    return stored


def main() -> int:
    parser = argparse.ArgumentParser(description="Make, store and score day-ahead price forecasts.")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--day", type=date.fromisoformat, help="one delivery day, Europe/Berlin: print its steps")
    which.add_argument("--days", type=int, help="the last N development days: make what is missing, then score")
    which.add_argument("--load-local", type=Path, metavar="DIR",
                       help="store the <day>.json forecasts of scripts/local_timestral.py, for a ClickHouse without aiForecast")
    parser.add_argument("--series", default="PRICE_DE_LU")
    parser.add_argument("--arm", default="prices_only", choices=sorted(ARMS),
                        help="with_weather: the forecast shown the weather as forecast the day before")
    parser.add_argument("--model", default="timestral-209m-local", help="the model name --load-local stores")
    parser.add_argument("--last", type=date.fromisoformat, default=LAST_DEVELOPMENT_DAY,
                        help="the last delivery day of --days; after 2026-10-15 once PREREG-PRICES.md is in force")
    args = parser.parse_args()
    if max(args.last, args.day or args.last) > LAST_DEVELOPMENT_DAY and not held_back_open():
        parser.error(f"{max(args.last, args.day or args.last)} is held back: PREREG-PRICES.md is not in force")
    if args.load_local:
        print(f"{load_local(args.load_local, args.series, args.model, args.arm)} days stored from {args.load_local}")
        return 0
    if args.day:
        started = time.monotonic()
        steps = steps_for(args.day, args.series, args.arm)
        print(f"{args.series} {args.day}: {len(steps)} steps from asof {asof_for(args.day)} UTC, "
              f"{time.monotonic() - started:.0f} s")
        for s in steps:
            print(f"{s['step']:>3} {s['ts']}  {s['median']:>8.1f}  [{s['q10']:.1f}, {s['q90']:.1f}]")
        return 0

    last = args.last
    first = last - timedelta(days=args.days - 1)
    started, made = time.monotonic(), 0
    for n in range(args.days):
        day = first + timedelta(days=n)
        made += not _stored(day, args.series, args.arm)
        steps_for(day, args.series, args.arm)
        if n % 10 == 9:
            print(f"  {n + 1} of {args.days} days, {time.monotonic() - started:.0f} s", file=sys.stderr)
    seconds = time.monotonic() - started
    models = run("SELECT arrayStringConcat(groupUniqArray(model), ', ') FROM {db:Identifier}.forecast_steps "
                 "WHERE arm = {arm:String} AND series = {series:String} AND asof BETWEEN {a:DateTime('UTC')} "
                 "AND {b:DateTime('UTC')}", {"db": DATABASE, "arm": args.arm, "series": args.series,
                                              "a": f"{asof_for(first):%Y-%m-%d %H:%M:%S}",
                                              "b": f"{asof_for(last):%Y-%m-%d %H:%M:%S}"}).strip()
    print(f"{made} forecasts made in {seconds:.0f} s"
          + (f" ({seconds / made:.1f} s each)" if made else "") + f", {args.days - made} were already stored. "
          f"Each: {CONTEXT} quarter-hours of history, one delivery day ahead. Arm: {args.arm}. Model: {models}.\n")
    found = quarter_hour_rows(args.series, first, last, args.arm)
    print(show(score(args.series, found), first, last))
    if args.arm != "prices_only":
        a = against_arm(args.series, found, quarter_hour_rows(args.series, first, last), "prices_only")
        if a["quarter_hours"]:
            print(f"  {args.arm} minus prices_only, mean absolute error on the same {a['quarter_hours']} "
                  f"quarter-hours: {a['mae']:.2f} - {a['other_mae']:.2f} = {a['difference']:+.2f}, "
                  f"90% interval [{a['low']:+.2f}, {a['high']:+.2f}]: {a['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
