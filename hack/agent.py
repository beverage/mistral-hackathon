"""The smallest agent loop: Mistral Large 4 reads a forecast and proposes one action.

    uv run python -m hack.agent
    uv run python -m hack.agent --runs 5 --effort low

The model has two of the tools in hack/tools.py. get_forecast returns
Timestral's forecast for the series and the time this run was started with;
the model can change neither, so it cannot look past `asof`. propose_action
stores one action id from config/actions.toml, a reason and the figures it
relied on, as a pending proposal. A person then decides: `python -m hack.decide`.

Each run is one Langfuse trace with two roles under it. The proposer has the
tools: a generation per Mistral call, an observation per tool call, and inside
get_forecast a span for the Timestral forecast. The critic, unless --no-critic,
is a second Mistral call that reads the stored proposal and the forecast it
rests on and says whether it agrees: its verdict goes to the reviews table, as
the score critic_verdict on the trace, and beside the proposal in hack.decide.
It decides nothing. Every generation carries its cost (config/prices.toml), so
the trace has the cost of the run. The proposal row keeps the trace id.

The backtest runs the proposer alone, as PREREG.md measured it.

Needs MISTRAL_API_KEY in the environment or in .env.
"""
import argparse
import json
import os
import statistics
import sys
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from langfuse import get_client, propagate_attributes
from mistralai.client import Mistral

from hack import catalogue, costs, store, tools, tracing
from hack.forecast import QUANTILES, last_reading

# Pinned. mistral-large-latest is an alias and will move to the next model.
MODEL = "mistral-large-4"
EFFORTS = ("low", "medium", "high")  # what Large 4 accepts; it uses high when none is sent

CALL_TIMEOUT_MS = 120_000  # one HTTP request to Mistral; the SDK does not retry unless told to
MAX_TURNS = 6

PRICES = tomllib.loads((Path(__file__).resolve().parent.parent / "config" / "prices.toml").read_text())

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
              tags: tuple[str, ...] = (), critic: bool = False) -> dict:
    """One agent run, as one Langfuse trace. Returns what loop() returns, plus the trace id,
    the critic's review (None without one) and what the run's model calls cost in dollars."""
    with propagate_attributes(trace_name="agent-run", tags=list(tags)), \
         get_client().start_as_current_observation(
             name="agent-run", as_type="agent",
             input={"series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "effort": effort or "default"}) as root:
        with get_client().start_as_current_observation(name="proposer", as_type="agent") as proposer:
            result = loop(client, series, asof, effort)
            proposer.update(output={"proposal_id": result["proposal_id"], "error": result["error"]})
        result["trace_id"] = tracing.current_trace_id()
        result["review"] = review(client, result["proposal_id"]) if critic and result["proposal_id"] else None
        calls = result["calls"] + ([result["review"]["call"]] if result["review"] else [])
        result["cost_usd"] = round(sum(call_cost(MODEL, c["prompt_tokens"], c["completion_tokens"]).get("total", 0)
                                       for c in calls), 6) if MODEL in PRICES else None
        root.update(
            output={"proposal_id": result["proposal_id"], "error": result["error"],
                    "action_id": (result["proposal"] or {}).get("action_id"),
                    "critic": (result["review"] or {}).get("verdict"), "cost_usd": result["cost_usd"]},
            level="ERROR" if result["error"] else "DEFAULT", status_message=result["error"])
    return result


def call_cost(model: str, prompt_tokens: int, completion_tokens: int) -> dict:
    """Dollars for one call, in the shape Langfuse takes as cost_details. Empty for a model with no price."""
    price = PRICES.get(model)
    if not price:
        return {}
    cost = {"input": prompt_tokens * price["input_per_mtok"] / 1e6,
            "output": completion_tokens * price["output_per_mtok"] / 1e6}
    return {**cost, "total": cost["input"] + cost["output"]}


CRITIC_PROMPT = """\
You are the critic. Another model has proposed one action for a person to approve or reject. You do not decide and \
you do not propose: you check the proposal before the person sees it.

Task the proposer was given:
{task}

Actions it could choose from:
{actions}

Check that the chosen action follows from the forecast and the costs, that the reason is consistent with the cited \
figures, and that the uncertainty (q10 to q90, q01 to q99) was weighed, not only the median.

Answer with a JSON object and nothing else: {{"verdict": "agree" or "concern", "note": "one or two sentences"}}.
"""


def parse_verdict(text: str) -> dict:
    """The critic's answer as {"verdict", "note"}. Anything unreadable is a concern, so the person looks twice."""
    try:
        answer = json.loads(text)
    except (TypeError, ValueError):
        return {"verdict": "concern", "note": f"the critic's answer could not be read: {str(text)[:200]}"}
    if not isinstance(answer, dict) or answer.get("verdict") not in ("agree", "concern"):
        return {"verdict": "concern", "note": f"the critic's answer had no verdict: {str(text)[:200]}"}
    return {"verdict": answer["verdict"], "note": str(answer.get("note") or "").strip()}


def review(client: Mistral, proposal_id: str) -> dict:
    """The critic: one Mistral call, no tools. Stores its verdict and scores the trace with it.

    A failed call is recorded as a concern: the proposal stays pending either way."""
    proposal = store.get_proposal(proposal_id)
    shown = store.get_forecast(proposal["forecast_id"])["shown"]
    task, model = catalogue.task(), costs.load()
    if model:
        task += "\n\n" + costs.describe(model)
    actions = "\n".join(f"- {a}: {d}" for a, d in catalogue.actions().items())
    messages = [
        {"role": "system", "content": CRITIC_PROMPT.format(task=task, actions=actions)},
        {"role": "user", "content": json.dumps({
            "forecast_shown": shown,
            "proposal": {k: proposal[k] for k in ("series", "asof", "action_id", "reason", "figures")}},
            default=str)},
    ]
    call = {"seconds": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "tool": None}
    started = time.monotonic()
    with get_client().start_as_current_observation(name="critic", as_type="agent", input={"proposal_id": proposal_id}) \
            as critic, get_client().start_as_current_observation(
                name="mistral-chat", as_type="generation", model=MODEL, input=messages,
                model_parameters={"reasoning_effort": "low", "response_format": "json_object"}) as generation:
        try:
            response = client.chat.complete(model=MODEL, messages=messages, response_format={"type": "json_object"},
                                            reasoning_effort="low", timeout_ms=CALL_TIMEOUT_MS)
            text = response.choices[0].message.content
            call.update(prompt_tokens=response.usage.prompt_tokens, completion_tokens=response.usage.completion_tokens)
            verdict = parse_verdict(text)
            generation.update(output=text, usage_details={"input": call["prompt_tokens"],
                                                          "output": call["completion_tokens"]},
                              **({"cost_details": call_cost(MODEL, call["prompt_tokens"], call["completion_tokens"])}
                                 if MODEL in PRICES else {}))
        except Exception as error:  # the critic failing must not lose the proposal
            verdict = {"verdict": "concern", "note": f"the critic's call failed: {type(error).__name__}"}
            generation.update(level="ERROR", status_message=verdict["note"])
        critic.update(output=verdict)
    call["seconds"] = round(time.monotonic() - started, 2)
    store.review(proposal_id, f"critic/{MODEL}", verdict["verdict"], verdict["note"])
    if proposal["trace_id"]:
        get_client().create_score(trace_id=proposal["trace_id"], name="critic_verdict", value=verdict["verdict"],
                                  data_type="CATEGORICAL", comment=verdict["note"] or None,
                                  score_id=f"critic-{proposal_id}")
    return {**verdict, "call": call}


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
            usage = (response.usage.prompt_tokens, response.usage.completion_tokens)
            generation.update(output=plain(message), usage_details={"input": usage[0], "output": usage[1]},
                              **({"cost_details": call_cost(MODEL, *usage)} if MODEL in PRICES else {}))
        tool_call = (message.tool_calls or [None])[0]
        result["calls"].append({
            "seconds": round(time.monotonic() - call_started, 2),
            "prompt_tokens": usage[0],
            "completion_tokens": usage[1],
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
    parser.add_argument("--no-critic", action="store_true", help="skip the critic's review: one Mistral call fewer")
    args = parser.parse_args()

    if not os.environ.get("MISTRAL_API_KEY"):
        print("ERROR: MISTRAL_API_KEY is not set.", file=sys.stderr)
        return 2
    client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
    asof = datetime.fromisoformat(args.asof)
    store.init()

    results = []
    for run in range(args.runs):
        result = run_agent(client, args.series, asof - timedelta(days=run), args.effort, tuple(args.tag),
                           critic=not args.no_critic)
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
        if good[0]["cost_usd"] is not None:
            print(f"cost:       {sum(r['cost_usd'] for r in good):.4f} $ in all, "
                  f"{statistics.median(r['cost_usd'] for r in good):.4f} $ median per run")
        print("decide with: uv run python -m hack.decide")
    return 0 if len(good) == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
