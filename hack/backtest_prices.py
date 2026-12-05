"""The prices backtest: what the battery would have earned on PRICE_DE_LU under each policy (PREREG-PRICES.md, 6).

    uv run python -m hack.backtest_prices              # development days, 1 October 2025 to 15 October 2026

Rows so far: every action of config/battery.toml taken every day (the naive policy is the one that earned most),
perfect hindsight over the list (`battery.best_action`), and the ceiling (`battery.best_free_plan`), which is not a
policy. The forecast-only and agent rows come next.

Prices come from hack.points. When ClickHouse does not answer, from data/history/prices/<series>.json as
scripts/pull_prices.py saved it. Either way nothing after the development period is read without --held-back.
"""
import argparse
import json
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from hack import battery, clickhouse

SERIES = "PRICE_DE_LU"
DEV_FIRST, DEV_LAST = date(2025, 10, 1), date(2026, 10, 15)
FILES = Path(__file__).resolve().parent.parent / "data" / "history" / "prices"


def load_prices(series: str, first: date, last: date, model: dict) -> dict[datetime, float]:
    """UTC time without a zone -> EUR/MWh, for the local days `first` to `last`."""
    start, end = battery.quarter_hours(first, model["battery"])[0], battery.quarter_hours(last, model["battery"])[-1]
    try:
        rows = clickhouse.rows("SELECT toString(ts) AS ts, value FROM hack.points WHERE series = {s:String} "
                               "AND ts BETWEEN {a:DateTime} AND {b:DateTime}",
                               {"s": series, "a": f"{start:%Y-%m-%d %H:%M:%S}", "b": f"{end:%Y-%m-%d %H:%M:%S}"})
        return {datetime.fromisoformat(row["ts"]): row["value"] for row in rows}
    except (urllib.error.URLError, OSError):
        raw = json.loads((FILES / f"{series}.json").read_text())
        known = {datetime.fromtimestamp(stamp, timezone.utc).replace(tzinfo=None): price
                 for stamp, price in zip(raw["unix_seconds"], raw["price"]) if price is not None}
        return {at: price for at, price in known.items() if start <= at <= end}


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(n) for n in range((last - first).days + 1)]


def backtest(model: dict, day_list: list[date], prices) -> dict:
    """Per day, the euros of every action, hindsight's choice and the ceiling; and the totals."""
    rows = []
    prices = dict(prices)
    for day in day_list:
        # battery.py rebuilds the dict it is given on every call: hand it the day alone, not the year
        today = {at: prices.get(at) for at in battery.quarter_hours(day, model["battery"])}
        worth = battery.values(model, day, today)
        best = max(worth, key=worth.get)  # the first in the file on a tie, as battery.best_action
        rows.append({"day": day, "values": worth, "hindsight": best,
                     "ceiling": battery.best_free_plan(model, day, today)["value"]})
    totals = {action["id"]: round(sum(row["values"][action["id"]] for row in rows), 2) for action in model["action"]}
    naive = max(totals, key=totals.get)
    return {"rows": rows, "totals": totals, "naive": naive,
            "naive_eur": totals[naive],
            "hindsight_eur": round(sum(row["values"][row["hindsight"]] for row in rows), 2),
            "ceiling_eur": round(sum(row["ceiling"] for row in rows), 2)}


def show(result: dict, series: str, first: date, last: date) -> str:
    rows, lines = result["rows"], []
    lines.append(f"{series}, delivery days {first} to {last}: {len(rows)} days. Euros, one cycle a day at most.")
    lines.append("")
    lines.append("| Action taken every day | Euros | Days it was hindsight's choice |")
    lines.append("| --- | ---: | ---: |")
    for action, euros in result["totals"].items():
        chosen = sum(row["hindsight"] == action for row in rows)
        mark = " (naive)" if action == result["naive"] else ""
        lines.append(f"| {action}{mark} | {euros:,.2f} | {chosen} |")
    lines.append("")
    lines.append("| Policy | Euros |")
    lines.append("| --- | ---: |")
    lines.append(f"| Naive: {result['naive']} every day | {result['naive_eur']:,.2f} |")
    lines.append(f"| Perfect hindsight over the list | {result['hindsight_eur']:,.2f} |")
    lines.append(f"| Ceiling: best free pair of blocks (not a policy) | {result['ceiling_eur']:,.2f} |")
    lines.append("")
    share = result["hindsight_eur"] / result["ceiling_eur"] if result["ceiling_eur"] else None
    lines.append(f"Achievable gain (hindsight minus naive): {result['hindsight_eur'] - result['naive_eur']:,.2f} EUR.")
    lines.append("Share of the ceiling the list reaches: " + (f"{share:.1%}." if share is not None else "undefined."))
    return "\n".join(lines)


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    model = battery.load()
    prices = load_prices(SERIES, DEV_FIRST, DEV_LAST, model)
    print(show(backtest(model, days(DEV_FIRST, DEV_LAST), prices), SERIES, DEV_FIRST, DEV_LAST))


if __name__ == "__main__":
    main()
