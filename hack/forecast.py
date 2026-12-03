"""Fetch a Timestral forecast for one series through SQL (sql/forecast.sql)."""
import csv
import io
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLICKHOUSE = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8125")
QUANTILES = ("median", "q10", "q90", "q01", "q99")

LAST_READING_SQL = """
SELECT ts, value FROM hack.points
WHERE series = {series:String} AND ts <= {asof:DateTime('UTC')}
ORDER BY ts DESC LIMIT 1 FORMAT TSVWithNames
"""


def _query(sql: str, params: dict, timeout_s: int) -> list[dict]:
    url = CLICKHOUSE + "/?" + urllib.parse.urlencode({f"param_{k}": v for k, v in params.items()})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=sql.encode()), timeout=timeout_s) as response:
            text = response.read().decode()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"ClickHouse refused: {' '.join(error.read().decode().split())[:300]}") from None
    return list(csv.DictReader(io.StringIO(text), delimiter="\t"))


def last_reading(series: str, asof: datetime) -> dict:
    """The newest reading at or before `asof` (UTC): {"ts", "value"}."""
    rows = _query(LAST_READING_SQL, {"series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}"}, timeout_s=30)
    if not rows:
        raise RuntimeError(f"no readings for {series} up to {asof}")
    return {"ts": rows[0]["ts"], "value": float(rows[0]["value"])}


def fetch_forecast(series: str, asof: datetime, horizon: int, context: int = 4096, step_s: int = 900) -> list[dict]:
    """One row per future step: step, ts (UTC), median, q10, q90, q01, q99.

    `asof` is the time of the last reading the model may see. The SQL function
    gives up after 190 s, so the HTTP timeout sits just above that.
    """
    params = {
        "series": series,
        "asof": f"{asof:%Y-%m-%d %H:%M:%S}",
        "context": context,
        "horizon": horizon,
        "step_s": step_s,
    }
    rows = _query((ROOT / "sql" / "forecast.sql").read_text(), params, timeout_s=200)
    if len(rows) != horizon:
        raise RuntimeError(f"forecast returned {len(rows)} rows, expected {horizon}")
    return [{"step": int(r["step"]), "ts": r["ts"], **{q: float(r[q]) for q in QUANTILES}} for r in rows]
