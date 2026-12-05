"""Score a proposal's trace afterwards: what its action earned, or a score given by hand.

    uv run python -m hack.score                 # realised_eur for every decided proposal whose day's prices are in
    uv run python -m hack.score p-1a2b3c4d      # the same for one proposal, decided or not
    uv run python -m hack.score p-1a2b3c4d outcome 0.8 --comment "earned close to the median forecast"

realised_eur is what the proposed action earned on its delivery day: battery.value at that day's prices in
hack.points, the figure to set beside forecast_eur. Nothing was traded, so it is what the action would have
brought in, whether the proposal was approved or rejected; the score's comment says which. A day is scored once
every one of its quarter-hours has a price, and a held-back day only once PREREG-PRICES.md is in force. Scoring
again overwrites the same score.

A score given by hand is a number, or a word for a categorical score.
"""
import argparse
import sys
from datetime import date, datetime

from hack import battery, price_forecast, store, tracing
from hack.clickhouse import rows


def day_prices(series: str, day: date, cfg: dict) -> dict[datetime, float]:
    """UTC time without a zone -> EUR/MWh, for the quarter-hours of the local `day` that have a price."""
    times = battery.quarter_hours(day, cfg)
    # the text gets its own name: aliased `ts`, it would hide the column in WHERE and ClickHouse refuses
    found = rows("SELECT toString(ts) AS at, value FROM {points_db:Identifier}.points WHERE series = {series:String} "
                 "AND ts BETWEEN {first:DateTime('UTC')} AND {last:DateTime('UTC')}",
                 {"points_db": price_forecast.DATABASE, "series": series,
                  "first": f"{times[0]:%Y-%m-%d %H:%M:%S}", "last": f"{times[-1]:%Y-%m-%d %H:%M:%S}"})
    return {datetime.fromisoformat(row["at"]): row["value"] for row in found}


def realised(proposal: dict) -> tuple[date, float]:
    """The proposal's delivery day, and the euros its action earned at that day's prices.

    Raises LookupError, with the reason, when that cannot be said: the proposal is not for a delivery day, the
    day is held back, or not every quarter-hour of it has a price. The last holds for `hold` too, which earns 0
    at any price: it is scored when its day is known, like the others."""
    forecast = store.get_forecast(proposal["forecast_id"])
    stored_day = forecast["shown"].get("day") if forecast else None
    if not stored_day:
        raise LookupError("its forecast is not a delivery day's")
    day = date.fromisoformat(stored_day)
    if day > price_forecast.LAST_DEVELOPMENT_DAY and not price_forecast.held_back_open():
        raise LookupError(f"{day} is held back until PREREG-PRICES.md is in force")
    model = battery.load()
    times = battery.quarter_hours(day, model["battery"])
    prices = day_prices(proposal["series"], day, model["battery"])
    missing = sum(at not in prices for at in times)
    if missing:
        raise LookupError(f"{missing} of the {len(times)} quarter-hours of {day} have no price")
    return day, battery.value(model, proposal["action_id"], day, prices)


def score_realised(proposal: dict) -> tuple[date, float]:
    """Put realised_eur on the proposal's trace. Returns what realised() returns, and raises as it does, and
    when the proposal has no trace."""
    if not proposal["trace_id"]:
        raise LookupError("it has no trace")
    day, euros = realised(proposal)
    decision = proposal["decision"]["decision"] if proposal["decision"] else "pending"
    tracing.record_score(proposal["trace_id"], "realised_eur", euros,
                         f"{proposal['action_id']} on {day}, at the day's prices. The proposal is {decision}.",
                         score_id=f"realised_eur-{proposal['proposal_id']}")
    return day, euros


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score the Langfuse trace of a proposal: what its action earned "
                                                 "on its delivery day, or a name and a value given here.")
    parser.add_argument("proposal_id", nargs="?", help="omitted: every decided proposal")
    parser.add_argument("name", nargs="?", help="a score given by hand; omitted: realised_eur, from the prices")
    parser.add_argument("value", nargs="?")
    parser.add_argument("--comment", default="")
    args = parser.parse_args(argv)
    if args.name and args.value is None:
        parser.error("a score given by hand needs a value")
    store.init()

    if args.name:
        try:
            proposal = store.get_proposal(args.proposal_id)
        except LookupError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 1
        if not proposal["trace_id"]:
            print(f"ERROR: proposal {args.proposal_id} has no trace", file=sys.stderr)
            return 1
        try:
            value: float | str = float(args.value)
        except ValueError:
            value = args.value
        tracing.record_score(proposal["trace_id"], args.name, value, args.comment)
        print(f"scored {args.name}={value} on {tracing.trace_url(proposal['trace_id'])}")
        return 0

    ids, scored = [args.proposal_id] if args.proposal_id else store.decided(), 0
    for proposal_id in ids:
        try:
            proposal = store.get_proposal(proposal_id)
            day, euros = score_realised(proposal)
        except LookupError as error:
            print(f"{proposal_id}  not scored: {error}")
            continue
        scored += 1
        print(f"{proposal_id}  {proposal['action_id']}  {day}  realised_eur {euros:,.2f}  "
              f"{tracing.trace_url(proposal['trace_id'])}")
    if not args.proposal_id:
        print(f"{scored} of {len(ids)} decided proposals scored")
    return 0 if scored or not args.proposal_id else 1


if __name__ == "__main__":
    sys.exit(main())
