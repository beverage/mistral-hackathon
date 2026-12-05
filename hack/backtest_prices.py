"""The prices backtest: what the battery would have earned on PRICE_DE_LU under each policy (PREREG-PRICES.md, 6).

    uv run python -m hack.backtest_prices              # development days, 1 October 2025 to 15 October 2026
    uv run python -m hack.backtest_prices --held-back  # once, when PREREG-PRICES.md is in force

Rows: every action of config/battery.toml taken every day (the naive policy is the one that earned most on
development days, and stays that one on held-back days), perfect hindsight over the list (`battery.best_action`),
the ceiling (`battery.best_free_plan`, not a policy), and forecast only: the action with the highest median on
Timestral's forecast, on the last --forecast-days days, when the forecast service answers, and the agent: one
run of vertical 3's agent per day on the same days. Its answers are kept in data/backtest-prices/ and committed;
only --ask-agent calls Mistral, for the days not kept yet, so printing the table again costs nothing.

Prices come from hack.points. When ClickHouse does not answer, from data/history/prices/<series>.json as
scripts/pull_prices.py saved it. Either way nothing after the development period is read without --held-back.
"""
import argparse
import hashlib
import json
import os
import urllib.error
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from hack import battery, clickhouse
from hack.cache import cached, stored

SERIES = "PRICE_DE_LU"
DEV_FIRST, DEV_LAST = date(2025, 10, 1), date(2026, 10, 15)
NAMED = [date(2026, 12, 3), date(2026, 12, 4)]  # reported by name whatever happened on them (PREREG-PRICES.md, 6)
PREREG = Path(__file__).resolve().parent.parent / "PREREG-PRICES.md"
FILES = Path(__file__).resolve().parent.parent / "data" / "history" / "prices"
LOCAL = Path(__file__).resolve().parent.parent / "data" / "cache" / "local-forecast"  # scripts/local_timestral.py
EFFORT = "low"  # PREREG-PRICES.md, 9
AGENT_DB = "hack_backtest_prices"  # the agent's proposals go here: nobody decides them and nothing runs
KEPT = "../backtest-prices"  # hack.cache kind, relative to data/cache/: the spec keeps the answers in data/backtest-prices/


def load_prices(series: str, first: date, last: date, model: dict) -> dict[datetime, float]:
    """UTC time without a zone -> EUR/MWh, for the local days `first` to `last`."""
    start, end = battery.quarter_hours(first, model["battery"])[0], battery.quarter_hours(last, model["battery"])[-1]
    try:
        # the text gets its own name: aliased `ts`, it would shadow the column in WHERE and ClickHouse refuses
        rows = clickhouse.rows("SELECT toString(ts) AS at, value FROM hack.points WHERE series = {s:String} "
                               "AND ts BETWEEN {a:DateTime} AND {b:DateTime}",
                               {"s": series, "a": f"{start:%Y-%m-%d %H:%M:%S}", "b": f"{end:%Y-%m-%d %H:%M:%S}"})
        print(f"Prices of {first} to {last}: read from ClickHouse, hack.points.")
        return {datetime.fromisoformat(row["at"]): row["value"] for row in rows}
    except (urllib.error.URLError, OSError) as error:
        print(f"Prices of {first} to {last}: ClickHouse unreachable ({error}), read from {FILES / f'{series}.json'}.")
        raw = json.loads((FILES / f"{series}.json").read_text())
        known = {datetime.fromtimestamp(stamp, timezone.utc).replace(tzinfo=None): price
                 for stamp, price in zip(raw["unix_seconds"], raw["price"]) if price is not None}
        return {at: price for at, price in known.items() if start <= at <= end}


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(n) for n in range((last - first).days + 1)]


def forecast_steps(day: date, model: dict) -> list[dict]:
    """Timestral's forecast for delivery day `day`: price_forecast.steps_for once it is on main, until then
    forecast.fetch_forecast from the last quarter-hour of the day before. Both need the stack's ClickHouse."""
    try:
        from hack import price_forecast
        return price_forecast.steps_for(day, SERIES)
    except ImportError:
        from hack import forecast
        times = battery.quarter_hours(day, model["battery"])
        return forecast.fetch_forecast(SERIES, times[0] - battery.STEP, horizon=len(times))


def local_steps(day: date) -> list[dict]:
    """The forecast scripts/local_timestral.py made on this laptop for `day`. FileNotFoundError when it has not."""
    return json.loads((LOCAL / SERIES / f"{day}.json").read_text())


@contextmanager
def agent_database():
    """Proposals made inside go to AGENT_DB, not to the database a person decides from."""
    from hack import store
    before, clickhouse.DB = clickhouse.DB, AGENT_DB
    try:
        store.init()
        yield
    finally:
        clickhouse.DB = before


def agent_answers(day_list: list[date], ask: bool) -> dict[date, dict]:
    """Delivery day -> the agent's kept answer {"action_id" (None: no valid proposal), "error", ...}.

    One run per day (PREREG-PRICES.md, 6): a kept answer is never asked again. A day not kept is run now if `ask`
    is set, and left out otherwise. A failed call to Mistral is not an answer: it stops, and the day is asked again
    on the next --ask-agent. The key holds a hash of the agent's prompt, so a changed prompt finds no kept answer.
    """
    from hack import agent, tracing  # mistralai and langfuse load only when the agent row is asked for
    prompt = hashlib.sha256(agent.system_prompt().encode()).hexdigest()[:16]
    client = agent.Mistral(api_key=os.environ["MISTRAL_API_KEY"]) if ask else None

    def run(day: date) -> dict:
        result = agent.run_agent(client, SERIES, day, EFFORT, tags=("backtest", "prices"))
        if result["failed_call"]:
            raise RuntimeError(f"the call to Mistral failed for {day}: {result['error']}")
        if not result["trace_id"]:  # PREREG-PRICES 6: every run is traced, so an untraced answer is never kept
            raise RuntimeError(f"the run for {day} has no Langfuse trace: check the LANGFUSE_ keys in .env")
        return {"action_id": (result["proposal"] or {}).get("action_id"), "error": result["error"],
                "proposal_id": result["proposal_id"], "trace_id": result["trace_id"],
                "seconds": result["total_s"], "cost_usd": result["cost_usd"]}

    found = {}
    with agent_database() if ask else nullcontext():
        try:
            for day in day_list:
                key = {"series": SERIES, "day": f"{day}", "model": agent.MODEL, "effort": EFFORT, "prompt": prompt}
                answer = cached(KEPT, key, lambda: run(day)) if ask else stored(KEPT, key)
                if answer is not None:
                    found[day] = answer
        finally:
            if ask:
                tracing.flush()
    return found


def spread(day_list: list[date], n: int | None) -> list[date]:
    """`n` days evenly spread over `day_list`, the first included; all of them when `n` is None or too large."""
    if not n or n >= len(day_list):
        return day_list
    return [day_list[len(day_list) * k // n] for k in range(n)]


def backtest(model: dict, day_list: list[date], prices, forecaster=None, naive: str | None = None,
             agent: dict[date, dict] | None = None) -> dict:
    """Per day, the euros of every action, hindsight's choice, the ceiling and, given a `forecaster`
    (day -> forecast rows), the forecast-only choice: the action with the highest median. Then the totals.
    `naive` is the action named on development days; without it, the one that earned most on `day_list`.
    `agent` (day -> kept answer) adds the agent's choice, `hold` when its run stored no valid proposal, and the
    risk checker's flag: the action loses money in the forecast's low case. Days without an answer are left out."""
    if agent is not None:
        day_list = [day for day in day_list if day in agent]
    rows = []
    prices = dict(prices)
    for day in day_list:
        # battery.py rebuilds the dict it is given on every call: hand it the day alone, not the year
        today = {at: prices.get(at) for at in battery.quarter_hours(day, model["battery"])}
        worth = battery.values(model, day, today)
        best = max(worth, key=worth.get)  # the first in the file on a tie, as battery.best_action
        row = {"day": day, "values": worth, "hindsight": best,
               "ceiling": battery.best_free_plan(model, day, today)["value"]}
        if forecaster:
            cases = battery.forecast_values(model, day, forecaster(day))
            median = {action: case["median"] for action, case in cases.items()}
            row["forecast_only"] = max(median, key=median.get)  # ties to the first in the file
        if agent is not None:
            row["agent"] = agent[day]["action_id"] or "hold"
            row["no_proposal"] = agent[day]["action_id"] is None
            from hack.agent import risk_verdict  # the checker's one rule, kept in vertical 3's file
            row["flagged"] = bool(forecaster) and risk_verdict(cases[row["agent"]]) == "concern"
            # every action but hold flagged: the flag is about the day, not the choice
            row["thin_day"] = bool(forecaster) and all(risk_verdict(case) == "concern"
                                                       for action, case in cases.items() if action != "hold")
        rows.append(row)
    totals = {action["id"]: round(sum(row["values"][action["id"]] for row in rows), 2) for action in model["action"]}
    naive = naive or max(totals, key=totals.get)
    out = {"rows": rows, "totals": totals, "naive": naive,
           "naive_eur": totals[naive],
           "hindsight_eur": round(sum(row["values"][row["hindsight"]] for row in rows), 2),
           "ceiling_eur": round(sum(row["ceiling"] for row in rows), 2)}
    if forecaster:
        out["forecast_only_eur"] = round(sum(row["values"][row["forecast_only"]] for row in rows), 2)
    if agent is not None:
        out["agent_eur"] = round(sum(row["values"][row["agent"]] for row in rows), 2)
    return out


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
    if "forecast_only_eur" in result:
        lines.append(f"| Forecast only: highest median of Timestral's forecast | {result['forecast_only_eur']:,.2f} |")
    if "agent_eur" in result:
        lines.append(f"| Agent: {EFFORT} effort, one run a day | {result['agent_eur']:,.2f} |")
    lines.append(f"| Perfect hindsight over the list | {result['hindsight_eur']:,.2f} |")
    lines.append(f"| Ceiling: best free pair of blocks (not a policy) | {result['ceiling_eur']:,.2f} |")
    lines.append("")
    share = result["hindsight_eur"] / result["ceiling_eur"] if result["ceiling_eur"] else None
    lines.append(f"Achievable gain (hindsight minus naive): {result['hindsight_eur'] - result['naive_eur']:,.2f} EUR.")
    if "forecast_only_eur" in result:
        gain, captured = result["hindsight_eur"] - result["naive_eur"], result["forecast_only_eur"] - result["naive_eur"]
        lines.append(f"Captured by forecast only (forecast only minus naive): {captured:,.2f} EUR, "
                     + (f"{captured / gain:.1%} of the achievable gain." if gain else "share undefined."))
    lines.append("Share of the ceiling the list reaches: " + (f"{share:.1%}." if share is not None else "undefined."))
    if "agent_eur" in result:
        lines += agent_lines(result)
    return "\n".join(lines)


def agent_lines(result: dict) -> list[str]:
    """Captured by the agent, runs without a proposal, the checker's flags and the misses (PREREG-PRICES.md, 6)."""
    rows, naive = result["rows"], result["naive"]
    gain, captured = result["hindsight_eur"] - result["naive_eur"], result["agent_eur"] - result["naive_eur"]
    flagged = [row for row in rows if row["flagged"]]
    unflagged = [row for row in rows if not row["flagged"]]

    def mean(some: list) -> float:
        return sum(row["values"][row["agent"]] for row in some) / len(some) if some else 0.0
    misses = [row for row in rows if row["values"][row["agent"]] < 0 or row["values"][row["agent"]] < row["values"][naive]]
    lines = [f"Captured by the agent (agent minus naive): {captured:,.2f} EUR, "
             + (f"{captured / gain:.1%} of the achievable gain." if gain else "share undefined."),
             f"Runs without a valid proposal, scored as hold: {sum(row['no_proposal'] for row in rows)}.",
             f"Risk checker's flags: {len(flagged)}; the flagged proposals earned "
             f"{sum(row['values'][row['agent']] for row in flagged):,.2f} EUR, against 0.00 for hold.",
             f"Mean euros a day: {mean(flagged):,.2f} on flagged days, {mean(unflagged):,.2f} on the others. "
             f"On {sum(row['thin_day'] for row in flagged)} of the {len(flagged)} flagged days every action but "
             "hold was flagged too: the flag marks a thin day, not a poor choice.",
             "", f"Misses: {len(misses)} days the agent's action lost money or earned less than {naive}.",
             "| Day | Agent | Euros | Naive's euros | Cost against naive |", "| --- | --- | ---: | ---: | ---: |"]
    for row in misses:
        mine, theirs = row["values"][row["agent"]], row["values"][naive]
        lines.append(f"| {row['day']} | {row['agent']}{' (flagged)' if row['flagged'] else ''} | {mine:,.2f} "
                     f"| {theirs:,.2f} | {max(theirs - mine, 0):,.2f} |")
    return lines


def last_whole_day(model: dict, prices: dict, after: date) -> date:
    """The last local day after `after` whose every quarter-hour has a price."""
    day = max(prices).date()
    while day > after and any(prices.get(at) is None for at in battery.quarter_hours(day, model["battery"])):
        day -= timedelta(1)
    return day


def named_days(result: dict) -> str:
    lines = ["", "Named days:"]
    for row in result["rows"]:
        if row["day"] in NAMED:
            chosen = {"naive": result["naive"], "hindsight": row["hindsight"],
                      **({"forecast only": row["forecast_only"]} if "forecast_only" in row else {}),
                      **({"agent": row["agent"]} if "agent" in row else {})}
            lines.append(f"  {row['day']}: " + ", ".join(f"{policy} {action} {row['values'][action]:,.2f}"
                                                          for policy, action in chosen.items()))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--forecast-days", type=int, default=60,
                        help="the last N development days get the forecast-only row (default 60, as vertical 1)")
    parser.add_argument("--ask-agent", action="store_true",
                        help="run the agent on the forecast days it has no kept answer for: calls Mistral, costs money")
    parser.add_argument("--agent-sample", type=int,
                        help="ask the agent on N days evenly spread over the forecast days, not on all of them")
    parser.add_argument("--held-back", action="store_true",
                        help="the days after 15 October 2026, once; refused until PREREG-PRICES.md is in force")
    args = parser.parse_args()
    if args.held_back and "Status: in force" not in PREREG.read_text().splitlines():
        raise SystemExit("REFUSED: PREREG-PRICES.md is not in force. No held-back price is read.")
    model = battery.load()
    year = backtest(model, days(DEV_FIRST, DEV_LAST), load_prices(SERIES, DEV_FIRST, DEV_LAST, model))
    first, last = DEV_LAST - timedelta(args.forecast_days - 1), DEV_LAST
    if args.held_back:
        prices = load_prices(SERIES, DEV_LAST + timedelta(1), date.today() + timedelta(1), model)
        first, last = DEV_LAST + timedelta(1), last_whole_day(model, prices, DEV_LAST)
    else:
        print(show(year, SERIES, DEV_FIRST, DEV_LAST))
        print()
        prices = load_prices(SERIES, first, last, model)
    forecaster = lambda day: forecast_steps(day, model)  # noqa: E731
    try:
        result = backtest(model, days(first, last), prices, forecaster, year["naive"])
    except (urllib.error.URLError, OSError) as error:
        try:
            forecaster = local_steps
            result = backtest(model, days(first, last), prices, forecaster, year["naive"])
            print("Forecast only: no forecast service, so Timestral-209M run on this laptop "
                  "(scripts/local_timestral.py), same weights and context, not the stored forecasts.")
        except FileNotFoundError:
            print(f"Forecast only, {first} to {last}: not run, no forecast service ({type(error).__name__}) "
                  "and no local forecast.")
            if not args.held_back:
                return
            forecaster = None
            result = backtest(model, days(first, last), prices, naive=year["naive"])
    print(show(result, SERIES, first, last) + (named_days(result) if args.held_back else ""))
    answers = agent_answers(spread(days(first, last), args.agent_sample), args.ask_agent)
    print()
    if not answers:
        print(f"Agent, {first} to {last}: not run, no kept answer (--ask-agent runs it, and costs money).")
        return
    result = backtest(model, days(first, last), prices, forecaster, year["naive"], answers)
    print(f"Agent: {len(answers)} of {len(days(first, last))} days have a kept answer; the table is on those days.")
    print(show(result, SERIES, result["rows"][0]["day"], result["rows"][-1]["day"])
          + (named_days(result) if args.held_back else ""))


if __name__ == "__main__":
    main()
