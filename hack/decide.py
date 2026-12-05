"""The human path: approve or reject a proposal. No model has access to this.

    uv run python -m hack.decide                        # list pending proposals
    uv run python -m hack.decide p-1a2b3c4d             # show one
    uv run python -m hack.decide p-1a2b3c4d approve     # record the approval, then run it as a dry run
    uv run python -m hack.decide p-1a2b3c4d reject --note "too uncertain"

Records who decided (--by, default your login name) and when, and attaches the
decision to the proposal's Langfuse trace. Deciding needs a terminal: the
command refuses when its input is not one, so a script or a model's tool call
cannot decide in passing.
"""
import argparse
import getpass
import sys

from hack import store, tracing


def show(proposal: dict) -> None:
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
        print(f"  critic  {review['verdict']} ({review['reviewer']}): {review['note']}")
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
    if not args.decision:
        show(proposal)
        return 0

    if not sys.stdin.isatty():
        print("ERROR: a decision must be made by a person at a terminal.", file=sys.stderr)
        return 2
    decision = {"approve": "approved", "reject": "rejected"}[args.decision]
    try:
        store.decide(args.proposal_id, decision, args.by or getpass.getuser(), args.note)
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    if decision == "approved":
        store.execute(args.proposal_id)
    proposal = store.get_proposal(args.proposal_id)
    show(proposal)
    tracing.record_decision(proposal)  # after the fact: the decision stands whether or not the trace takes it
    if proposal["trace_id"]:
        print(f"  trace   {tracing.trace_url(proposal['trace_id'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
