"""Forecast every series in hack.points with one SQL statement, and store the result.

    uv run python -m hack.forecast_all
    uv run python -m hack.forecast_all --asof "2026-10-08 03:00:00" --horizon 96

ClickHouse does the work (sql/forecast_all.sql): it gathers each series'
history, calls Timestral once per series and writes the forecasts into the
table series_forecasts, each row with when it was made and by which model.
This prints one line per series and is one span in Langfuse.
"""
import argparse
import secrets
import sys
import time
from datetime import datetime
from pathlib import Path

from langfuse import get_client, propagate_attributes

from hack import store, tracing
from hack.clickhouse import rows, run
from hack.forecast import MODEL

FORECAST_ALL_SQL = Path(__file__).resolve().parent.parent / "sql" / "forecast_all.sql"

SUMMARY_SQL = """
SELECT series, any(asof) AS asof, count() AS steps,
       argMin(median, step) AS median_first, argMax(median, step) AS median_last,
       argMax(q10, step) AS q10_last, argMax(q90, step) AS q90_last
FROM {db:Identifier}.series_forecasts WHERE run_id = {run_id:String}
GROUP BY series ORDER BY series
"""


def forecast_all(asof: datetime, horizon: int, context: int = 4096, step_s: int = 900) -> tuple[str, list[dict]]:
    """Run the statement. Returns the run id and one summary row per series."""
    run_id = "r-" + secrets.token_hex(4)
    params = {"run_id": run_id, "model": MODEL, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "context": context,
              "horizon": horizon, "step_s": step_s}
    with propagate_attributes(trace_name="forecast-all"), get_client().start_as_current_observation(
            name="timestral-forecast-all", as_type="span", input=params,
            metadata={"model": MODEL, "called_through": "aiForecast() in ClickHouse"}) as span:
        run(FORECAST_ALL_SQL.read_text(), params, timeout_s=600)  # up to 190 s per series on the model side
        summary = rows(SUMMARY_SQL, {"run_id": run_id})
        span.update(output={"series": len(summary), "rows": sum(int(r["steps"]) for r in summary)})
    return run_id, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Forecast every series from SQL and store the forecasts.")
    parser.add_argument("--asof", default="2100-01-01 00:00:00", help="UTC; default is each series' newest reading")
    parser.add_argument("--horizon", type=int, default=96, help="steps ahead, at most 256")
    args = parser.parse_args()
    store.init()
    started = time.monotonic()
    run_id, summary = forecast_all(datetime.fromisoformat(args.asof), args.horizon)
    tracing.flush()
    for row in summary:
        print(f"{row['series']:12} as of {row['asof']}  {row['steps']} steps  median {row['median_first']} -> "
              f"{row['median_last']}  (q10 {row['q10_last']}, q90 {row['q90_last']} at the end)")
    print(f"{len(summary)} series forecast by {MODEL} in {time.monotonic() - started:.1f} s, run {run_id}")
    return 0 if summary else 1


if __name__ == "__main__":
    sys.exit(main())
