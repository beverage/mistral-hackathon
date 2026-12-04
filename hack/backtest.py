"""The backtest: Timestral against naive baselines, then what each policy would have paid.

    uv run python -m hack.backtest                       # development period: a check of the harness
    uv run python -m hack.backtest --days 30 --agent     # its last 30 days, asking the agent too
    uv run python -m hack.backtest --held-back --agent   # the pre-registered run
    uv run python -m hack.backtest --held-back --first-run   # its table of 4 December 2026 again

PREREG.md fixes what is measured and what counts as better; the constants
below are that file in code. The held-back readings reach the database only
through `scripts/load_series.py --held-back`, which refuses until PREREG.md is
in force.

Layer 1, the forecast, is in this file. Layer 2, the three policies, is in
hack/policies.py and needs the cost model in config/costs.toml.

Forecasts and the agent's answers are kept in data/cache/, so printing the
table again calls no model. --agent asks Mistral for the decision times that
have no answer yet. Each run is one Langfuse trace tagged `backtest`, with a
span per forecast made; each agent run is a trace of its own with the same tag.
"""
import argparse
import os
import random
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from langfuse import get_client, propagate_attributes
from mistralai.client import Mistral

from hack import costs, forecast, policies, tools, tracing
from hack.cache import cached
from hack.clickhouse import run
from hack.policies import ZONE

ROOT = Path(__file__).resolve().parent.parent

CLOCK_HOURS = (5, 11, 17, 23)  # local time. The first is the decision time: when the level is read for the day
HORIZONS_H = (6, 12, 24, 36, 48, 60)
PRIMARY_H = (24, 48)
STEPS = 256  # 64 hours, the longest forecast the model service gives
LEVELS = (("q10", 0.1), ("median", 0.5), ("q90", 0.9))  # pinball loss is the mean over these

DEV_END = datetime(2026, 10, 15, 21, 45)  # UTC. 15 October 23:45 local: the last development reading
DEV_FIRST = date(2025, 10, 16)  # the development run covers the year before the held-back period
HELD_BACK_FIRST = date(2026, 10, 16)
# UTC. The last reading the held-back run of 4 December 2026 had (the download of 3 December, 22:30 local).
# PREREG.md lets a newer download extend the held-back period; --first-run stops here, so that run's table
# prints again whatever has been loaded since.
FIRST_RUN_LAST = datetime(2026, 12, 3, 21, 30)

BLOCK_DAYS, RESAMPLES, SEED = 5, 2000, 20261204  # the bootstrap behind "beats" and "loses"


def cut_offs(first: date, last_reading: datetime) -> list[tuple[date, datetime]]:
    """(local day, UTC time) for every clock hour from `first` on whose whole forecast window is in the data."""
    latest = last_reading - timedelta(seconds=STEPS * tools.STEP_S)
    found, day = [], first
    while True:
        for hour in CLOCK_HOURS:
            utc = datetime(day.year, day.month, day.day, hour, tzinfo=ZONE).astimezone(timezone.utc)
            if utc.replace(tzinfo=None) > latest:
                return found
            found.append((day, utc.replace(tzinfo=None)))
        day += timedelta(days=1)


def readings(series: str, first: datetime, last: datetime) -> dict[datetime, float]:
    text = run("SELECT ts, value FROM hack.points WHERE series = {series:String} "
               "AND ts >= {first:DateTime('UTC')} AND ts <= {last:DateTime('UTC')} ORDER BY ts FORMAT TSV",
               {"series": series, "first": f"{first:%Y-%m-%d %H:%M:%S}", "last": f"{last:%Y-%m-%d %H:%M:%S}"},
               timeout_s=120)
    return {datetime.fromisoformat(ts): float(value)
            for ts, value in (line.split("\t") for line in text.splitlines())}


def pinball(outcome: float, quantile: float, level: float) -> float:
    return level * (outcome - quantile) if outcome >= quantile else (1 - level) * (quantile - outcome)


def compare(values: dict[datetime, float], origin: datetime, steps: list[dict]) -> dict[int, dict]:
    """Per horizon, how Timestral and the baselines did for one cut-off time.

    A horizon is left out if a reading it needs is missing.
    """
    last, day_before = values.get(origin), values.get(origin - timedelta(hours=24))
    found = {}
    for hours in HORIZONS_H:
        outcome, row = values.get(origin + timedelta(hours=hours)), steps[hours * 3600 // tools.STEP_S - 1]
        if last is None or day_before is None or outcome is None:
            continue
        found[hours] = {
            "persistence": abs(outcome - last),
            "drift": abs(outcome - (last + (last - day_before) * hours / 24)),
            "timestral": abs(outcome - row["median"]),
            "pinball": sum(pinball(outcome, row[name], level) for name, level in LEVELS) / len(LEVELS),
            "in80": row["q10"] <= outcome <= row["q90"],
            "in98": row["q01"] <= outcome <= row["q99"],
        }
    return found


def interval(by_day: list[list[float]], seed: str) -> tuple[float, float]:
    """90% interval for the mean of all values, resampling whole days in blocks of BLOCK_DAYS in a row.

    Blocks, because forecasts from neighbouring cut-off times miss in the same
    direction; resampling them one by one would make the interval too narrow.
    """
    rng, days = random.Random(seed), len(by_day)
    sums, counts = [sum(day) for day in by_day], [len(day) for day in by_day]
    blocks = -(-days // BLOCK_DAYS)  # enough blocks to cover the period once
    means = []
    while len(means) < RESAMPLES:
        starts = [rng.randrange(days) for _ in range(blocks)]
        picked = [(start + k) % days for start in starts for k in range(BLOCK_DAYS)]  # wraps round at the end
        if n := sum(counts[day] for day in picked):
            means.append(sum(sums[day] for day in picked) / n)
    means.sort()
    return means[RESAMPLES // 20], means[RESAMPLES - RESAMPLES // 20 - 1]


def verdict(low: float, high: float) -> str:
    return "beats" if high < 0 else "loses" if low > 0 else "no clear difference"


def summarise(days: list[date], scored: list[tuple[date, dict[int, dict]]]) -> list[dict]:
    """One row per horizon: the means, and Timestral's error against each baseline with its interval."""
    table = []
    for hours in HORIZONS_H:
        rows = [(day, result[hours]) for day, result in scored if hours in result]
        if not rows:
            continue
        line = {"horizon_h": hours, "n": len(rows)}
        for name in ("persistence", "drift", "timestral", "pinball", "in80", "in98"):
            line[name] = sum(row[name] for _, row in rows) / len(rows)
        for baseline in ("persistence", "drift"):
            by_day = [[row["timestral"] - row[baseline] for day, row in rows if day == this] for this in days]
            low, high = interval(by_day, f"{SEED}-{hours}-{baseline}")
            line[f"against_{baseline}"] = {"difference": line["timestral"] - line[baseline], "low": low,
                                           "high": high, "verdict": verdict(low, high)}
        table.append(line)
    return table


def prereg() -> tuple[str, str]:
    """PREREG.md's status line and the commit it was last changed in (with a mark if it has changed since)."""
    path = ROOT / "PREREG.md"
    status = next((line[8:].strip() for line in path.read_text().splitlines() if line.startswith("Status: ")),
                  "no status line") if path.exists() else "missing"

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(ROOT), *args, "--", "PREREG.md"],
                              capture_output=True, text=True).stdout.strip()

    commit = git("log", "-1", "--format=%h") or "not committed"
    return status, commit + (", with uncommitted changes" if git("status", "--porcelain") else "")


def show(table: list[dict]) -> None:
    def against(cell: dict) -> str:
        return f"{cell['difference']:+6.2f} ({cell['low']:+.2f} to {cell['high']:+.2f})  {cell['verdict']}"

    print("\nMean absolute error, cm. Timestral against a baseline: the difference with its 90% interval. "
          "Below zero is better.")
    print(f"{'horizon':>7} {'n':>5} {'persistence':>12} {'drift':>7} {'Timestral':>10}   "
          f"{'against persistence':<42} against drift")
    for line in table:
        mark = "*" if line["horizon_h"] in PRIMARY_H else " "
        print(f"{line['horizon_h']:>4} h{mark} {line['n']:>5} {line['persistence']:>12.2f} {line['drift']:>7.2f} "
              f"{line['timestral']:>10.2f}   {against(line['against_persistence']):<42} "
              f"{against(line['against_drift'])}")
    print("* primary horizons")

    print("\nPinball loss (mean over the levels 0.1, 0.5, 0.9; a baseline's is half its absolute error) "
          "and how often the outcome was inside Timestral's intervals.")
    print(f"{'horizon':>7} {'persistence':>12} {'drift':>7} {'Timestral':>10} {'inside 80%':>11} {'inside 98%':>11}")
    for line in table:
        print(f"{line['horizon_h']:>4} h  {line['persistence'] / 2:>12.2f} {line['drift'] / 2:>7.2f} "
              f"{line['pinball']:>10.2f} {line['in80']:>10.0%} {line['in98']:>10.0%}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Backtest the forecast against naive baselines and print the table.")
    parser.add_argument("--series", default="KAUB_W")
    parser.add_argument("--held-back", action="store_true",
                        help="the pre-registered run on readings after 15 October 2026")
    parser.add_argument("--days", type=int,
                        help="development period only: the last DAYS days of it, not the whole year")
    parser.add_argument("--until", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="development period only: end the window on this day, with --days")
    parser.add_argument("--first-run", action="store_true",
                        help="with --held-back: use only the readings the run of 4 December 2026 had, so its "
                             "table prints again after newer readings are loaded")
    parser.add_argument("--agent", action="store_true",
                        help="ask the agent at every decision time that has no answer yet; this calls Mistral")
    parser.add_argument("--detail", action="store_true", help="also print one line per decision time")
    args = parser.parse_args()
    if args.held_back and (args.days or args.until or args.series != "KAUB_W"):
        parser.error("PREREG.md fixes the held-back run: KAUB_W, the whole window. No --days, --until or --series.")
    if args.until and not args.days:
        parser.error("--until needs --days.")
    if args.first_run and not args.held_back:
        parser.error("--first-run goes with --held-back.")
    if args.agent and not args.held_back and not args.days:
        parser.error("--agent over the whole development year is about 700 calls to Mistral. Give --days as well.")
    if args.agent and not os.environ.get("MISTRAL_API_KEY"):
        parser.error("--agent needs MISTRAL_API_KEY in the environment or in .env.")

    status, commit = prereg()
    if args.held_back and (status != "in force" or "uncommitted" in commit or commit == "not committed"):
        print(f"REFUSED: PREREG.md must be in force and committed first. It is: {status} ({commit}).",
              file=sys.stderr)
        return 2
    first_day, last = HELD_BACK_FIRST if args.held_back else DEV_FIRST, DEV_END
    if args.until:  # never past the development period
        last = min(DEV_END, datetime(args.until.year, args.until.month, args.until.day, 21, 45))
    if args.days:
        first_day = last.date() - timedelta(days=args.days)
    start = datetime(first_day.year, first_day.month, first_day.day) - timedelta(days=2)
    if args.held_back:  # every reading loaded, as PREREG.md says, unless only the first run's are wanted
        last = FIRST_RUN_LAST if args.first_run else datetime(2100, 1, 1)
    values = readings(args.series, start, last)
    if not values or (args.held_back and max(values) <= DEV_END) or (args.first_run and max(values) < last):
        print("ERROR: the readings are not in the database. For the held-back period: "
              "uv run python -I scripts/load_series.py --held-back", file=sys.stderr)
        return 1
    origins = cut_offs(first_day, max(values))
    days = sorted({day for day, _ in origins})
    period = "held-back period" if args.held_back else "development period: a check of the harness, not evidence"

    print(f"Backtest: {args.series}, {period}")
    print(f"PREREG.md: {status} ({commit})")
    print(f"{len(origins)} cut-off times, {origins[0][1]:%Y-%m-%d %H:%M} to {origins[-1][1]:%Y-%m-%d %H:%M} UTC, "
          f"readings up to {max(values):%Y-%m-%d %H:%M} UTC. Each forecast: {tools.CONTEXT} readings of history, "
          f"{STEPS} steps ahead, {forecast.MODEL}.")

    started, made, scored = time.monotonic(), 0, []
    tag = "held-back" if args.held_back else "development"
    with propagate_attributes(trace_name="backtest-forecast", tags=["backtest", tag]), \
         get_client().start_as_current_observation(
             name="backtest-forecast", as_type="span",
             input={"series": args.series, "period": period, "cut_offs": len(origins),
                    "first": f"{origins[0][1]:%Y-%m-%d %H:%M:%S}", "last": f"{origins[-1][1]:%Y-%m-%d %H:%M:%S}",
                    "context": tools.CONTEXT, "steps": STEPS, "prereg": f"{status} ({commit})"}) as root:
        for count, (day, origin) in enumerate(origins, 1):
            def fetch(origin=origin):
                nonlocal made
                made += 1
                return forecast.fetch_forecast(args.series, origin, STEPS,
                                               context=tools.CONTEXT, step_s=tools.STEP_S)
            key = {"series": args.series, "asof": f"{origin:%Y-%m-%d %H:%M:%S}", "context": tools.CONTEXT,
                   "steps": STEPS, "step_s": tools.STEP_S, "model": forecast.MODEL}
            scored.append((day, compare(values, origin, cached("forecast", key, fetch))))
            if count % 100 == 0:
                print(f"  {count} of {len(origins)} forecasts, {time.monotonic() - started:.0f} s", file=sys.stderr)
        table = summarise(days, scored)
        root.update(output={"forecasts_made": made, "from_cache": len(origins) - made, "table": table})
        trace_id = tracing.current_trace_id()
    dropped = len(origins) * len(HORIZONS_H) - sum(line["n"] for line in table)
    print(f"\nLayer 1: the forecast. {made} forecasts made in {time.monotonic() - started:.0f} s, "
          f"{len(origins) - made} from the cache. {dropped} comparisons dropped for a missing reading.")
    show(table)
    print(f"trace: {tracing.trace_url(trace_id)}")

    print("\nLayer 2: the decision")
    model = costs.load()
    if model is None:
        print("Not run: there is no cost model yet (config/costs.toml).")
    else:
        decisions = origins[::len(CLOCK_HOURS)]  # the first cut-off time of each day
        client = Mistral(api_key=os.environ["MISTRAL_API_KEY"]) if args.agent else None
        proposed = policies.proposals(client, args.series, decisions, tag, ask=args.agent)
        rows = policies.replay(values, decisions, model, proposed)
        policies.show(rows, policies.summarise(rows), model["unit"], args.detail)
    tracing.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
