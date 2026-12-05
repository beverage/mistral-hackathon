"""Backtest, layer 2: what each policy would have paid at every decision time.

Three policies (PREREG.md, section 6): the default action every time, the
agent's proposal, and perfect hindsight. Called by hack/backtest.py.

The agent is asked once per decision time. Its answer is kept in
data/cache/agent/, so the table prints again without a call to Mistral and one
run stays the one sample. Its proposals go to a database of their own: nobody
approves them and nothing runs.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from hack import agent, catalogue, clickhouse, costs, store
from hack.cache import cached, stored

ZONE = ZoneInfo("Europe/Berlin")  # the clock the loading day is read on
EFFORT = "low"  # the agent's reasoning effort in the backtest
DATABASE = "hack_backtest"  # where the backtest's proposals go, away from the ones a person decides

# The key of the kept answers in data/cache/agent/: a hash of the prompt and the tools the agent had on
# 4 December 2026, when it was asked about the Rhine. The agent has since moved to the battery, so the hash is
# written down here: worked out from today's prompt it would match none of them.
KEPT_PROMPT = "ddee6f15028fc530"


def days_later(origin: datetime, days: int) -> datetime:
    """The same local clock time `days` days after `origin`; both are UTC. Not always 24 hours times `days`."""
    local = origin.replace(tzinfo=timezone.utc).astimezone(ZONE)
    later = datetime.combine(local.date() + timedelta(days=days), local.time(), tzinfo=ZONE)
    return later.astimezone(timezone.utc).replace(tzinfo=None)


def replay(values: dict[datetime, float], decisions: list, model: dict, proposed: dict) -> list[dict]:
    """One row per decision time: what each action cost, and which action each policy took.

    `proposed` maps a decision time to the agent's action id, or to None when
    its run stored no valid proposal; that run is scored as the default action.
    A decision time with a missing reading is left out.
    """
    waits, default = catalogue.wait_days(), model["default_action"]
    rows = []
    for day, origin in decisions:
        level = {action: values.get(days_later(origin, days)) for action, days in waits.items()}
        if None in level.values():
            continue
        cost = {action: costs.surcharge(model, level[action]) + model["waiting_cost_per_day"] * waits[action]
                for action in waits}
        row = {"day": day, "level": level, "cost": cost, "default": default,
               "hindsight": min(waits, key=lambda action: (cost[action], waits[action]))}  # the earliest on a tie
        if origin in proposed:
            row["agent"], row["no_proposal"] = proposed[origin] or default, proposed[origin] is None
        rows.append(row)
    return rows


def summarise(rows: list[dict]) -> dict:
    """Totals per policy, the share of the achievable gain the agent captured, and its false alarms."""
    def total(policy: str) -> float:
        return sum(row["cost"][row[policy]] for row in rows)

    found = {"decisions": len(rows), "default": total("default"), "hindsight": total("hindsight"),
             "days_with_gain": sum(row["cost"][row["hindsight"]] < row["cost"][row["default"]] for row in rows),
             "agent_runs": sum("agent" in row for row in rows)}
    found["achievable"] = found["default"] - found["hindsight"]
    if rows and found["agent_runs"] == len(rows):  # the agent is compared only once it has an answer for every time
        alarms = [row["cost"][row["agent"]] - row["cost"][row["default"]] for row in rows
                  if row["cost"][row["agent"]] > row["cost"][row["default"]]]
        found.update(agent=total("agent"), captured=found["default"] - total("agent"),
                     no_proposal=sum(row["no_proposal"] for row in rows),
                     waited=sum(row["agent"] != row["default"] for row in rows),
                     false_alarms=len(alarms), false_alarm_cost=sum(alarms))
        found["share"] = found["captured"] / found["achievable"] if found["achievable"] else None
    return found


@contextmanager
def own_database():
    """Proposals made inside go to the backtest's database, not to the one a person decides from."""
    before, clickhouse.DB = clickhouse.DB, DATABASE
    try:
        store.init()
        yield
    finally:
        clickhouse.DB = before


def proposals(client, series: str, decisions: list, tag: str, ask: bool) -> dict:
    """Decision time -> the agent's action id (None if its run stored no valid proposal), for every time known.

    A time not yet in the cache is run now if `ask` is set, and left out
    otherwise. The key includes the prompt and the tools the answers were given (KEPT_PROMPT).
    """
    def run(origin: datetime) -> dict:
        result = agent.run_agent(client, series, origin, EFFORT, tags=("backtest", tag))
        if result["failed_call"]:  # not the model's answer: stop, so that the run can be made again
            raise RuntimeError(f"the call to Mistral failed at {origin}: {result['error']}")
        return {"action_id": (result["proposal"] or {}).get("action_id"), "error": result["error"],
                "proposal_id": result["proposal_id"], "trace_id": result["trace_id"],
                "seconds": result["total_s"], "calls": result["calls"]}

    found = {}
    with own_database():
        for _, origin in decisions:
            key = {"series": series, "asof": f"{origin:%Y-%m-%d %H:%M:%S}", "model": agent.MODEL,
                   "effort": EFFORT, "prompt": KEPT_PROMPT}
            answer = cached("agent", key, lambda: run(origin)) if ask else stored("agent", key)
            if answer is not None:
                found[origin] = answer["action_id"]
    return found


def show(rows: list[dict], summary: dict, unit: str, detail: bool) -> None:
    waits = catalogue.wait_days()
    print(f"\nCost of each policy over {summary['decisions']} decision times, in {unit}.")
    print(f"{'policy':<32} {'total':>9}")
    print(f"{'default (' + rows[0]['default'] + ')':<32} {summary['default']:>9,.0f}")
    if "agent" in summary:
        print(f"{'agent (' + agent.MODEL + ', ' + EFFORT + ')':<32} {summary['agent']:>9,.0f}")
    print(f"{'perfect hindsight':<32} {summary['hindsight']:>9,.0f}")
    print(f"Achievable gain (default minus hindsight): {summary['achievable']:,.0f}, "
          f"on {summary['days_with_gain']} of {summary['decisions']} decision times.")
    if "agent" not in summary:
        print(f"Agent: answers for {summary['agent_runs']} of {summary['decisions']} decision times. "
              "--agent asks for the rest (it calls Mistral).")
    else:
        share = "undefined, there was nothing to gain" if summary["share"] is None else f"{summary['share']:.0%}"
        print(f"Captured by the agent (default minus agent): {summary['captured']:,.0f}. Share of the achievable "
              f"gain: {share}.")
        print(f"The agent chose to wait {summary['waited']} times. False alarms (it waited and paid more than "
              f"loading that day): {summary['false_alarms']}, costing {summary['false_alarm_cost']:,.0f}, "
              "already counted above.")
        print(f"Runs without a valid proposal, scored as the default: {summary['no_proposal']}.")
    if detail:
        actions = sorted(waits, key=waits.get)
        heads = " ".join(f"{'level +' + str(waits[action]) + 'd':>9} {'cost':>6}" for action in actions)
        print(f"\n{'decision day':<12} {heads}  {'hindsight':<12} agent")
        for row in rows:
            cells = " ".join(f"{row['level'][action]:>9.0f} {row['cost'][action]:>6.0f}" for action in actions)
            note = " (no proposal)" if row.get("no_proposal") else ""
            print(f"{row['day']:%Y-%m-%d}   {cells}  {row['hindsight']:<12} {row.get('agent', '-')}{note}")
