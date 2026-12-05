"""Proposals, human decisions and the dry-run action log, kept in ClickHouse.

The approval gate is in execute(). The action-log row is written by an
INSERT ... SELECT that reads the decisions table: unless a person's approval
is recorded there, the statement selects nothing and nothing is logged.

decide() and execute() are for the human path (hack/decide.py). The tools a
model can call (hack/tools.py) use neither.
"""
import json
import secrets
from pathlib import Path

from hack import catalogue
from hack.clickhouse import insert, rows, run

SCHEMA = Path(__file__).resolve().parent.parent / "sql" / "proposals.sql"

# The gate. Inserts one row only if the proposal has exactly one decision, that
# decision is an approval, and it has not been executed before.
GATE_SQL = """
INSERT INTO {db:Identifier}.action_log (proposal_id, action_id, dry_run, message)
SELECT proposal_id, action_id, 1, {message:String}
FROM {db:Identifier}.proposals
WHERE proposal_id = {id:String}
  AND (SELECT count() FROM {db:Identifier}.decisions WHERE proposal_id = {id:String} AND decision = 'approved') = 1
  AND (SELECT count() FROM {db:Identifier}.decisions WHERE proposal_id = {id:String} AND decision = 'rejected') = 0
  AND (SELECT count() FROM {db:Identifier}.action_log WHERE proposal_id = {id:String}) = 0
"""


class NotApproved(Exception):
    """Raised when something tries to execute a proposal no person has approved."""


def init() -> None:
    """Create the database and tables if they are missing.

    The schema file is split on semicolons, so it must have none inside a comment."""
    for statement in SCHEMA.read_text().split(";"):
        if statement.strip():
            run(statement)


def save_forecast(series: str, asof: str, horizon: int, shown: dict, model: str = "") -> str:
    """Record exactly what a model was shown, and which forecast model made it. Returns the forecast id."""
    forecast_id = "f-" + secrets.token_hex(4)
    insert("forecasts", {"forecast_id": forecast_id, "series": series, "asof": asof,
                         "horizon": horizon, "shown": json.dumps(shown), "model": model})
    return forecast_id


def get_forecast(forecast_id: str) -> dict | None:
    found = rows("SELECT * FROM {db:Identifier}.forecasts WHERE forecast_id = {id:String}", {"id": forecast_id})
    if not found:
        return None
    return {**found[0], "shown": json.loads(found[0]["shown"])}


def propose(forecast_id: str, series: str, asof: str, action_id: str, reason: str, figures: list,
            proposed_by: str, trace_id: str = "") -> str:
    """Store a proposal. It is pending: no decision row exists yet. Returns its id."""
    proposal_id = "p-" + secrets.token_hex(4)
    insert("proposals", {"proposal_id": proposal_id, "forecast_id": forecast_id, "series": series, "asof": asof,
                         "action_id": action_id, "reason": reason, "figures": json.dumps(figures),
                         "proposed_by": proposed_by, "trace_id": trace_id})
    return proposal_id


def get_proposal(proposal_id: str) -> dict:
    """The proposal with its status, its decision (who, when) and its dry run, if any."""
    found = rows("SELECT * FROM {db:Identifier}.proposals WHERE proposal_id = {id:String}", {"id": proposal_id})
    if not found:
        raise LookupError(f"no proposal {proposal_id}")
    decisions = rows("SELECT decision, decided_by, decided_at, note FROM {db:Identifier}.decisions "
                     "WHERE proposal_id = {id:String} ORDER BY decided_at", {"id": proposal_id})
    log = rows("SELECT executed_at, dry_run, message FROM {db:Identifier}.action_log "
               "WHERE proposal_id = {id:String} ORDER BY executed_at", {"id": proposal_id})
    reviews = rows("SELECT reviewer, verdict, note, reviewed_at FROM {db:Identifier}.reviews "
                   "WHERE proposal_id = {id:String} ORDER BY reviewed_at", {"id": proposal_id})
    status = "executed" if log else decisions[0]["decision"] if decisions else "pending"
    return {**found[0], "figures": json.loads(found[0]["figures"]), "status": status,
            "decision": decisions[0] if decisions else None, "execution": log[0] if log else None,
            "review": reviews[-1] if reviews else None}


def review(proposal_id: str, reviewer: str, verdict: str, note: str) -> None:
    """Record a reviewer's verdict on a proposal: the risk checker's. It changes nothing about the gate: only a
    person decides."""
    if verdict not in ("agree", "concern"):
        raise ValueError("verdict must be 'agree' or 'concern'")
    get_proposal(proposal_id)  # raises if there is no such proposal
    insert("reviews", {"proposal_id": proposal_id, "reviewer": reviewer, "verdict": verdict, "note": note})


def pending() -> list[dict]:
    """Proposals nobody has decided yet, oldest first."""
    return rows("SELECT proposal_id, created_at, series, asof, action_id, reason FROM {db:Identifier}.proposals "
                "WHERE proposal_id NOT IN (SELECT proposal_id FROM {db:Identifier}.decisions) ORDER BY created_at")


def decided() -> list[str]:
    """The ids of the proposals a person has approved or rejected, oldest first."""
    return [row["proposal_id"] for row in rows(
        "SELECT proposal_id FROM {db:Identifier}.proposals "
        "WHERE proposal_id IN (SELECT proposal_id FROM {db:Identifier}.decisions) ORDER BY created_at")]


def decide(proposal_id: str, decision: str, decided_by: str, note: str = "") -> dict:
    """Record a person's decision: who and, by the database clock, when. A decision is final."""
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be 'approved' or 'rejected'")
    if not decided_by.strip():
        raise ValueError("a decision needs the name of the person who made it")
    status = get_proposal(proposal_id)["status"]
    if status != "pending":
        raise ValueError(f"proposal {proposal_id} is already {status}")
    insert("decisions", {"proposal_id": proposal_id, "decision": decision,
                         "decided_by": decided_by.strip(), "note": note})
    return get_proposal(proposal_id)


def execute(proposal_id: str) -> dict:
    """Carry out an approved proposal as a dry run: one row in action_log, nothing else."""
    before = get_proposal(proposal_id)
    description = catalogue.actions().get(before["action_id"], "action no longer in the catalogue")
    message = (f"DRY RUN. Would carry out '{before['action_id']}': {description} "
               "Nothing was sent or changed outside this table.")
    run(GATE_SQL, {"id": proposal_id, "message": message})
    after = get_proposal(proposal_id)
    if before["status"] != "approved" or after["status"] != "executed":
        raise NotApproved(f"proposal {proposal_id} is {before['status']}: only an approved proposal can be executed")
    return after
