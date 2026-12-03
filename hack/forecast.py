"""Fetch a Timestral forecast for one series through SQL (sql/forecast.sql)."""
import csv
import io
from datetime import datetime
from pathlib import Path

from hack.clickhouse import rows, run

FORECAST_SQL = Path(__file__).resolve().parent.parent / "sql" / "forecast.sql"
QUANTILES = ("median", "q10", "q90", "q01", "q99")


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
    found = list(csv.DictReader(io.StringIO(run(FORECAST_SQL.read_text(), params, timeout_s=200)), delimiter="\t"))
    if len(found) != horizon:
        raise RuntimeError(f"forecast returned {len(found)} rows, expected {horizon}")
    return [{"step": int(r["step"]), "ts": r["ts"], **{q: float(r[q]) for q in QUANTILES}} for r in found]
