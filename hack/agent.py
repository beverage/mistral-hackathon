"""The smallest agent loop: Mistral Large 4 reads a forecast and proposes one action.

    uv run python -m hack.agent
    uv run python -m hack.agent --runs 5 --effort low

The model has two of the tools in hack/tools.py. get_forecast returns
Timestral's forecast for the series and the time this run was started with;
the model can change neither, so it cannot look past `asof`. propose_action
stores one action id from config/actions.toml, a reason and the figures it
relied on, as a pending proposal. A person then decides: `python -m hack.decide`.

Each run is one Langfuse trace: a generation per Mistral call, an observation
per tool call, and inside get_forecast a span for the Timestral forecast. The
proposal row keeps the trace id.

Needs MISTRAL_API_KEY in the environment or in .env.
"""
import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime, timedelta

from langfuse import get_client, propagate_attributes
from mistralai.client import Mistral

from hack import catalogue, costs, store, tools, tracing
from hack.forecast import QUANTILES, last_reading

# Pinned. mistral-large-latest is an alias and will move to the next model.
MODEL = "mistral-large-4"
EFFORTS = ("low", "medium", "high")  # what Large 4 accepts; it uses high when none is sent

CALL_TIMEOUT_MS = 120_000  # one HTTP request to Mistral; the SDK does not retry unless told to
MAX_TURNS = 6

SYSTEM_PROMPT = """\
You advise on one operational decision. You never act: you propose one action, and a person approves or rejects it.

Task:
{task}

Actions you may propose. Choose exactly one id:
{actions}

How to work:
1. Call get_forecast once to see the quantile forecast.
2. Call propose_action with the forecast_id, one action id, a short reason, and the figures you relied on.

Quote figures exactly as get_forecast returned them. Never invent a figure.
"""


def system_prompt() -> str:
    """The task, what the actions cost (once config/costs.toml exists) and the catalogue."""
    task, model = catalogue.task(), costs.load()
    if model:
        task += "\n\n" + costs.describe(model)
    actions = "\n".join(f"- {action_id}: {description}" for action_id, description in catalogue.actions().items())
    return SYSTEM_PROMPT.format(task=task, actions=actions)


def tool_definitions() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "get_forecast",
                "description": (
                    "Quantile forecast of the series from now on, one row every "
                    f"{tools.EVERY_HOURS} hours: median, q10, q90, q01, q99. Times are UTC."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "horizon_hours": {
                            "type": "integer",
                            "minimum": tools.EVERY_HOURS,
                            "maximum": tools.MAX_HORIZON_HOURS,
                            "description": "How far ahead to forecast, in hours.",
                        }
                    },
                    "required": ["horizon_hours"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "propose_action",
                "description": "Propose one action for a person to approve or reject. Call once, after get_forecast.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "forecast_id": {"type": "string", "description": "As returned by get_forecast."},
                        "action_id": {"type": "string", "enum": list(catalogue.actions())},
                        "reason": {"type": "string", "description": "Two or three sentences."},
                        "forecast_figures": {
                            "type": "array",
                            "minItems": 1,
                            "description": "The figures the proposal rests on, copied from get_forecast.",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "ts": {"type": "string", "description": "Row time, as returned."},
                                    "quantile": {
                                        "type": "string",
                                        "enum": [*QUANTILES, "observed"],
                                        "description": "Use observed for the last reading.",
                                    },
                                    "value": {"type": "number"},
                                },
                                "required": ["ts", "quantile", "value"],
                            },
                        },
                    },
                    "required": ["forecast_id", "action_id", "reason", "forecast_figures"],
                },
            },
        },
    ]


def run_agent(client: Mistral, series: str, asof: datetime, effort: str | None = None,
              tags: tuple[str, ...] = ()) -> dict:
    """One agent run, as one Langfuse trace. Returns what loop() returns, plus the trace id."""
    with propagate_attributes(trace_name="agent-run", tags=list(tags)), \
         get_client().start_as_current_observation(
             name="agent-run", as_type="agent",
             input={"series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "effort": effort or "default"}) as root:
        result = loop(client, series, asof, effort)
        result["trace_id"] = tracing.current_trace_id()
        root.update(
            output={"proposal_id": result["proposal_id"], "error": result["error"],
                    "action_id": (result["proposal"] or {}).get("action_id")},
            level="ERROR" if result["error"] else "DEFAULT", status_message=result["error"])
    return result


def plain(message) -> dict:
    """A chat message as a dict, for the trace. The SDK returns its own objects."""
    return message if isinstance(message, dict) else message.model_dump(exclude_none=True)


def loop(client: Mistral, series: str, asof: datetime, effort: str | None) -> dict:
    """The conversation. Returns the id of the pending proposal (or an error), with what each step took.

    `failed_call` is set when a request to Mistral failed, as against the
    model failing to produce a valid proposal: the first can be run again.
    """
    latest = last_reading(series, asof)
    messages = [
        {"role": "system", "content": system_prompt()},
        {
            "role": "user",
            "content": f"Series {series}. It is {asof:%Y-%m-%d %H:%M} UTC. "
            f"The last reading is {latest['value']:g} at {latest['ts']} UTC. What do you propose?",
        },
    ]
    result = {"series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "model": MODEL, "effort": effort or "default",
              "proposal_id": None, "proposal": None, "error": None, "failed_call": False, "invalid": [],
              "calls": [], "forecast_s": 0.0}
    started = time.monotonic()

    for _ in range(MAX_TURNS):
        call_started = time.monotonic()
        with get_client().start_as_current_observation(
                name="mistral-chat", as_type="generation", model=MODEL, input=[plain(m) for m in messages],
                model_parameters={"reasoning_effort": effort or "default", "tool_choice": "any"}) as generation:
            try:
                response = client.chat.complete(
                    model=MODEL,
                    messages=messages,
                    tools=tool_definitions(),
                    tool_choice="any",  # every turn must be a tool call
                    parallel_tool_calls=False,
                    timeout_ms=CALL_TIMEOUT_MS,
                    **({"reasoning_effort": effort} if effort else {}),
                )
            except Exception as error:  # timeout, network, API refusal: the run fails, loudly
                result["error"], result["failed_call"] = f"{type(error).__name__}: {str(error)[:300]}", True
                generation.update(level="ERROR", status_message=result["error"])
                break
            message = response.choices[0].message
            generation.update(output=plain(message), usage_details={
                "input": response.usage.prompt_tokens, "output": response.usage.completion_tokens})
        tool_call = (message.tool_calls or [None])[0]
        result["calls"].append({
            "seconds": round(time.monotonic() - call_started, 2),
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "tool": tool_call.function.name if tool_call else None,
        })
        if tool_call is None:
            result["error"] = "the model answered without a tool call"
            break
        messages.append(message)

        arguments = tool_call.function.arguments
        args = json.loads(arguments) if isinstance(arguments, str) else arguments

        if tool_call.function.name == "get_forecast":
            forecast_started = time.monotonic()
            output = tools.get_forecast(series, args.get("horizon_hours"), asof)
            result["forecast_s"] += round(time.monotonic() - forecast_started, 2)
        elif tool_call.function.name == "propose_action":
            output = tools.propose_action(args.get("forecast_id"), args.get("action_id"), args.get("reason"),
                                          args.get("forecast_figures"), proposed_by=MODEL)
            if "proposal_id" in output:
                result["proposal_id"], result["proposal"] = output["proposal_id"], args
                break
            result["invalid"].append(output["problems"])  # the model sees why and may try again
        else:
            output = {"error": f"unknown tool {tool_call.function.name}"}

        messages.append({"role": "tool", "name": tool_call.function.name,
                         "content": json.dumps(output), "tool_call_id": tool_call.id})
    else:
        result["error"] = f"no valid proposal after {MAX_TURNS} model calls"

    result["total_s"] = round(time.monotonic() - started, 2)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the agent loop and print proposals and timings.")
    parser.add_argument("--series", default="KAUB_W")
    parser.add_argument("--asof", default="2026-10-08 03:00:00", help="UTC; each further run goes back one day")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--effort", choices=EFFORTS, help="reasoning effort; omitted means the model's default")
    parser.add_argument("--tag", action="append", default=[], help="a tag for the Langfuse trace; may be repeated")
    args = parser.parse_args()

    if not os.environ.get("MISTRAL_API_KEY"):
        print("ERROR: MISTRAL_API_KEY is not set.", file=sys.stderr)
        return 2
    client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
    asof = datetime.fromisoformat(args.asof)
    store.init()

    results = []
    for run in range(args.runs):
        result = run_agent(client, args.series, asof - timedelta(days=run), args.effort, tuple(args.tag))
        results.append(result)
        print(json.dumps(result, indent=2))
        print(f"trace: {tracing.trace_url(result['trace_id'])}")
    tracing.flush()  # a short script must send its traces before it exits

    good = [r for r in results if r["proposal_id"]]
    call_times = [call["seconds"] for r in results for call in r["calls"]]
    print(f"\n{len(good)} of {len(results)} runs stored a pending proposal, effort {args.effort or 'default'}")
    if call_times:
        print(f"model call: median {statistics.median(call_times):.2f} s, max {max(call_times):.2f} s, n {len(call_times)}")
    if good:
        totals = [r["total_s"] for r in good]
        print(f"whole run:  median {statistics.median(totals):.2f} s, max {max(totals):.2f} s")
        print("decide with: uv run python -m hack.decide")
    return 0 if len(good) == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
