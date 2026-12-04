"""Everything a model can call: three functions. None of them approves,
rejects or executes; that is a person's job (hack/decide.py).

The MCP server (hack/server.py) and the Mistral loop (hack/agent.py) both wrap
these, so there is one implementation of each tool.

Every call is traced (hack/tracing.py): one observation per tool call, and
inside get_forecast a span for the forecast itself, which no SDK would trace
for us because it is SQL, not an LLM call.
"""
import os
from datetime import datetime

from langfuse import get_client

from hack import catalogue, store, tracing
from hack.forecast import QUANTILES, fetch_forecast, last_reading

STEP_S = 900  # seconds between readings
CONTEXT = 4096  # readings of history the forecast model is given
EVERY_HOURS = 6  # a model sees one forecast row per this many hours
MAX_HORIZON_HOURS = 64  # the model service forecasts at most 256 steps

# The model service does not report which model it runs. This is what scripts/lib.sh starts it with.
FORECAST_MODEL = os.environ.get("TIMESERIES_MODEL", "timestral-209m")


def forecast_summary(steps: list[dict]) -> dict:
    """A few numbers that say what the forecast looks like, for the trace."""
    first, last = steps[0], steps[-1]
    return {"steps": len(steps), "first_ts": first["ts"], "last_ts": last["ts"],
            "median_first": first["median"], "median_last": last["median"],
            "median_min": min(s["median"] for s in steps), "median_max": max(s["median"] for s in steps),
            "q10_last": last["q10"], "q90_last": last["q90"]}


@tracing.tool
def get_forecast(series: str, horizon_hours: int, asof: datetime) -> dict:
    """Quantile forecast from `asof` on, plus the last reading. What is returned
    is stored, so a later proposal can be checked against it."""
    if not isinstance(horizon_hours, int) or not EVERY_HOURS <= horizon_hours <= MAX_HORIZON_HOURS:
        return {"error": f"horizon_hours must be an integer from {EVERY_HOURS} to {MAX_HORIZON_HOURS}"}
    try:
        latest = last_reading(series, asof)
    except LookupError as error:
        return {"error": str(error)}
    horizon = horizon_hours * 3600 // STEP_S
    per_row = EVERY_HOURS * 3600 // STEP_S
    with get_client().start_as_current_observation(
            name="timestral-forecast", as_type="span",
            input={"series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "horizon": horizon,
                   "context": CONTEXT, "step_s": STEP_S},
            metadata={"model": FORECAST_MODEL, "called_through": "aiForecast() in ClickHouse"}) as span:
        steps = fetch_forecast(series, asof, horizon, context=CONTEXT, step_s=STEP_S)
        span.update(output=forecast_summary(steps))
    shown = {
        "last_reading": latest,
        "forecast": [{k: v for k, v in row.items() if k != "step"}
                     for row in steps if row["step"] % per_row == 0 or row["step"] == horizon],
    }
    forecast_id = store.save_forecast(series, f"{asof:%Y-%m-%d %H:%M:%S}", horizon, shown)
    return {"forecast_id": forecast_id, "series": series, **shown}


def figure_problems(figures, shown: dict) -> list[str]:
    """Why the cited figures are not acceptable. Every figure must be one the model was shown."""
    if not isinstance(figures, list) or not figures:
        return ["forecast_figures needs at least one figure"]
    seen = {(shown["last_reading"]["ts"], "observed"): shown["last_reading"]["value"]}
    for row in shown["forecast"]:
        seen.update({(row["ts"], q): row[q] for q in QUANTILES})
    problems = []
    for figure in figures:
        key = (figure.get("ts"), figure.get("quantile")) if isinstance(figure, dict) else None
        if key not in seen:
            problems.append(f"{figure} is not a row and quantile that get_forecast returned")
        elif not isinstance(figure.get("value"), (int, float)) or abs(figure["value"] - seen[key]) > 0.05:
            problems.append(f"{figure}: get_forecast returned {seen[key]}")
    return problems


@tracing.tool
def propose_action(forecast_id: str, action_id: str, reason: str, forecast_figures: list,
                   proposed_by: str) -> dict:
    """Store one proposal as pending, if it is well formed. It changes nothing else.

    The row keeps the id of the Langfuse trace this call is part of, so the
    person's decision can be attached to that trace later."""
    forecast = store.get_forecast(forecast_id)
    if forecast is None:
        return {"error": "invalid proposal", "problems": [f"no forecast {forecast_id}: call get_forecast first"]}
    problems = []
    if action_id not in catalogue.actions():
        problems.append(f"action_id must be one of {list(catalogue.actions())}")
    if not str(reason or "").strip():
        problems.append("reason is empty")
    problems += figure_problems(forecast_figures, forecast["shown"])
    if problems:
        return {"error": "invalid proposal", "problems": problems}
    proposal_id = store.propose(forecast_id, forecast["series"], forecast["asof"], action_id, reason.strip(),
                                forecast_figures, proposed_by, tracing.current_trace_id())
    return {"proposal_id": proposal_id, "status": "pending",
            "note": "Stored. A person must approve or reject it; nothing happens until then."}


@tracing.tool
def get_proposal(proposal_id: str) -> dict:
    """A proposal with its status: pending, approved, rejected or executed."""
    try:
        return store.get_proposal(proposal_id)
    except LookupError as error:
        return {"error": str(error)}
