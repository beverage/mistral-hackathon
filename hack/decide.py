"""The human path: approve or reject a proposal. No model has access to this.

    uv run python -m hack.decide                        # list pending proposals
    uv run python -m hack.decide p-1a2b3c4d             # show one as a card; at a terminal, ask for the decision
    uv run python -m hack.decide p-1a2b3c4d approve     # record the approval, then run it as a dry run
    uv run python -m hack.decide p-1a2b3c4d reject --note "too uncertain"

Records who decided (--by, default your login name) and when, and attaches the
decision to the proposal's Langfuse trace. Deciding needs a terminal: the
command refuses when its input is not one, so a script or a model's tool call
cannot decide in passing. Asked at the card, only the whole word decides:
"approve" or "reject". Anything else, Enter included, leaves it pending.

A proposal made on a day of prices is shown as a card (hack/card.py): the
forecast's band, the windows, every action's euros, the critic's verdict. It
is the fallback for the approval console. Colour is on when the output is a
terminal; NO_COLOR=1 turns it off.
"""
import argparse
import getpass
import os
import sys

from hack import card, store, tracing


def at_terminal() -> bool:
    return sys.stdin.isatty()


def show(proposal: dict) -> bool:
    """Print the proposal: as a card when its forecast has a day to draw, as plain rows when not. True for a card."""
    forecast = store.get_forecast(proposal["forecast_id"])
    as_card = bool(forecast) and card.fits(forecast["shown"])
    if as_card:
        print(card.render(proposal, forecast["shown"], colour=sys.stdout.isatty() and "NO_COLOR" not in os.environ))
    else:
        rows(proposal)
    try:
        link = tracing.trace_url(proposal["trace_id"])
    except Exception:  # the proposal is shown whether or not Langfuse answers
        link = ""
    if link:
        print(f"{'TRACE':<{card.LABEL}}{link}" if as_card else f"  trace   {link}")
    return as_card


def rows(proposal: dict) -> None:
    print(f"{proposal['proposal_id']}  {proposal['status']}")
    print(f"  action  {proposal['action_id']}   series {proposal['series']} as of {proposal['asof']} UTC")
    print(f"  from    {proposal['proposed_by']}, {proposal['created_at']} UTC")
    print(f"  reason  {proposal['reason']}")
    for figure in proposal["figures"]:
        if "case" in figure:  # an action's euros in one case
            print(f"  figure  {figure['action_id']:24} {figure['case']:6} {figure['value']:>10,.2f} EUR")
        else:  # a proposal from before the battery cites a row of a level forecast
            print(f"  figure  {figure['ts']}  {figure['quantile']:8} {figure['value']}")
    if proposal["review"]:
        review = proposal["review"]
        print(f"  review  {review['verdict']} ({review['reviewer']}): {review['note']}")
    if proposal["decision"]:
        decision = proposal["decision"]
        note = f" ({decision['note']})" if decision["note"] else ""
        print(f"  {decision['decision']} by {decision['decided_by']} at {decision['decided_at']} UTC{note}")
    if proposal["execution"]:
        print(f"  {proposal['execution']['message']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List pending proposals, show one, or approve or reject it.")
    parser.add_argument("proposal_id", nargs="?")
    parser.add_argument("decision", nargs="?", choices=("approve", "reject"))
    parser.add_argument("--by", help="who is deciding; default is your login name")
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    store.init()

    if not args.proposal_id:
        waiting = store.pending()
        for proposal in waiting:
            print(f"{proposal['proposal_id']}  {proposal['action_id']:12} {proposal['series']} as of "
                  f"{proposal['asof']} UTC  {proposal['reason'][:70]}")
        print(f"{len(waiting)} pending")
        return 0

    try:
        proposal = store.get_proposal(args.proposal_id)
    except LookupError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    by, asked = args.by or getpass.getuser(), False
    if not args.decision:
        asked = show(proposal)
        if not asked or proposal["status"] != "pending" or not at_terminal():
            return 0
        answer = input(f"\nDecide as {by}? Type approve or reject, or press Enter to leave it pending: ")
        if answer.strip().lower() not in ("approve", "reject"):
            print("Left pending.")
            return 0
        args.decision = answer.strip().lower()

    if not at_terminal():
        print("ERROR: a decision must be made by a person at a terminal.", file=sys.stderr)
        return 2
    decision = {"approve": "approved", "reject": "rejected"}[args.decision]
    try:
        store.decide(args.proposal_id, decision, by, args.note)
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    if decision == "approved":
        store.execute(args.proposal_id)
    proposal = store.get_proposal(args.proposal_id)
    if asked:  # the card is on screen above: add what happened under it
        print("\n".join(card.outcome(proposal, card.painter(sys.stdout.isatty() and "NO_COLOR" not in os.environ))))
    else:
        show(proposal)
    tracing.record_decision(proposal)  # after the fact: the decision stands whether or not the trace takes it
    return 0


if __name__ == "__main__":
    sys.exit(main())
