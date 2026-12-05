"""Langfuse tracing: what is attached to a trace after the run has ended.

The run itself is traced where it happens: hack/agent.py opens one trace per
agent run and a generation per Mistral call; hack/tools.py adds an observation
per tool call and a span for the Timestral forecast. This module adds what
comes later, as scores on the trace: the person's decision, and how it turned out.

Where traces go is decided by three environment variables (.env):
LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_BASE_URL. Set
LANGFUSE_TRACING_ENABLED=false to send nothing; the tests do.
"""
import functools
import inspect
from datetime import date, datetime

from langfuse import get_client


def tool(function):
    """Record every call of a tool as an observation: its arguments in, its result out.

    Called inside an agent run it lands in that run's trace. Called on its own,
    as through the MCP server, it starts a trace of its own.
    """
    @functools.wraps(function)
    def traced(*args, **kwargs):
        given = inspect.signature(function).bind(*args, **kwargs).arguments
        # Times are written out as text: Langfuse would label a datetime without a zone as local time, and ours are UTC.
        given = {k: f"{v:%Y-%m-%d %H:%M:%S}" if isinstance(v, datetime) else f"{v:%Y-%m-%d}" if isinstance(v, date)
                 else v for k, v in given.items()}
        with get_client().start_as_current_observation(
                name=function.__name__, as_type="tool", input=given) as observation:
            output = function(*args, **kwargs)
            refused = isinstance(output, dict) and "error" in output
            observation.update(output=output, level="WARNING" if refused else "DEFAULT")
            return output
    return traced


def current_trace_id() -> str:
    """The id of the trace this code is running in, or "" outside any trace."""
    return get_client().get_current_trace_id() or ""


def trace_url(trace_id: str) -> str:
    """The address of a trace in Langfuse, or "" when there is no trace or Langfuse cannot give one.

    The SDK asks Langfuse for the project to build the address, and raises with no keys or no connection. The
    address is only ever printed, after a decision or a score already stands, so that must not end a command."""
    if not trace_id:
        return ""
    try:
        return get_client().get_trace_url(trace_id=trace_id) or ""
    except Exception:
        return ""


def record_decision(proposal: dict) -> None:
    """Attach a person's decision to the proposal's trace, as a score named human_decision.

    The comment says who decided, when, and what the dry run logged. It is a
    score and not a new step in the trace on purpose: the SDK marks anything
    added to a finished trace as a second root of it, with a trace name of
    its own. A score leaves the trace as it was.
    """
    trace_id, decision = proposal.get("trace_id"), proposal.get("decision")
    if not trace_id or not decision:
        return
    comment = f"{decision['decided_by']} at {decision['decided_at']} UTC"
    if decision["note"]:
        comment += f": {decision['note']}"
    if proposal.get("execution"):
        comment += f". {proposal['execution']['message']}"
    langfuse = get_client()
    langfuse.create_score(
        trace_id=trace_id, name="human_decision", value=decision["decision"], data_type="CATEGORICAL",
        comment=comment, metadata={"proposal_id": proposal["proposal_id"], "action_id": proposal["action_id"]},
        score_id=f"decision-{proposal['proposal_id']}",  # the same id again overwrites, so a retry adds nothing
    )
    langfuse.flush()


def record_score(trace_id: str, name: str, value: float | str, comment: str = "", score_id: str | None = None) -> None:
    """Add a score to a trace afterwards, for example how the decision turned out.

    With a `score_id`, sending the same score again overwrites it: hack.score gives realised_eur one."""
    langfuse = get_client()
    langfuse.create_score(trace_id=trace_id, name=name, value=value, comment=comment or None,
                          **({"score_id": score_id} if score_id else {}))
    langfuse.flush()


def flush() -> None:
    """Send what is buffered. A short script must call this before it exits."""
    get_client().flush()
