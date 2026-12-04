"""Fetch a Timestral forecast for one series through SQL (sql/forecast.sql).

Every forecast is a span in the current Langfuse trace. It is SQL, not an LLM
call, so no SDK would trace it for us.
"""
import csv
import io
import os
from datetime import datetime
from pathlib import Path

from langfuse import get_client

from hack.clickhouse import rows, run

FORECAST_SQL = Path(__file__).resolve().parent.parent / "sql" / "forecast.sql"
QUANTILES = ("median", "q10", "q90", "q01", "q99")

# The model service does not report which model it runs. This is what scripts/lib.sh starts it with.
MODEL = os.environ.get("TIMESERIES_MODEL", "timestral-209m")


def last_reading(series: str, asof: datetime | None = None) -> dict:
    """The newest reading, at or before `asof` (UTC) if given: {"ts", "value"}."""
    found = rows("SELECT ts, value FROM hack.points "
                 "WHERE series = {series:String} AND ts <= {asof:DateTime('UTC')} ORDER BY ts DESC LIMIT 1",
                 {"series": series, "asof": f"{asof or datetime(2100, 1, 1):%Y-%m-%d %H:%M:%S}"})
    if not found:
        raise LookupError(f"no readings for series {series}")
    return found[0]


def fetch_forecast(series: str, asof: datetime, horizon: int, context: int = 4096, step_s: int = 900) -> list[dict]:
    """One row per future step: step, ts (UTC), median, q10, q90, q01, q99.

    `asof` is the time of the last reading the model may see. The SQL function
    gives up after 190 s, so the HTTP timeout sits just above that.
    """
    params = {"series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "context": context,
              "horizon": horizon, "step_s": step_s}
    with get_client().start_as_current_observation(
            name="timestral-forecast", as_type="span", input=params,
            metadata={"model": MODEL, "called_through": "aiForecast() in ClickHouse"}) as span:
        found = list(csv.DictReader(io.StringIO(run(FORECAST_SQL.read_text(), params, timeout_s=200)),
                                    delimiter="\t"))
        if len(found) != horizon:
            raise RuntimeError(f"forecast returned {len(found)} rows, expected {horizon}")
        steps = [{"step": int(r["step"]), "ts": r["ts"], **{q: float(r[q]) for q in QUANTILES}} for r in found]
        span.update(output=summary(steps))
    return steps


def summary(steps: list[dict]) -> dict:
    """A few numbers that say what the forecast looks like, for the trace."""
    first, last = steps[0], steps[-1]
    return {"steps": len(steps), "first_ts": first["ts"], "last_ts": last["ts"],
            "median_first": first["median"], "median_last": last["median"],
            "median_min": min(s["median"] for s in steps), "median_max": max(s["median"] for s in steps),
            "q10_last": last["q10"], "q90_last": last["q90"]}
