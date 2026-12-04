"""Add a score to a proposal's trace afterwards, for example how the decision turned out.

    uv run python -m hack.score p-1a2b3c4d outcome 0.8 --comment "level fell 9 cm, as forecast"

The value is a number, or a word for a categorical score.
"""
import argparse
import sys

from hack import store, tracing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add a score to the Langfuse trace of a proposal.")
    parser.add_argument("proposal_id")
    parser.add_argument("name")
    parser.add_argument("value")
    parser.add_argument("--comment", default="")
    args = parser.parse_args(argv)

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


if __name__ == "__main__":
    sys.exit(main())
