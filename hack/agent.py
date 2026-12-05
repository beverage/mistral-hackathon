"""The smallest agent loop: Mistral Large 4 reads a forecast and proposes one action.

    uv run python -m hack.agent --day 2026-10-15
    uv run python -m hack.agent --runs 5 --effort low

The model has two of the tools in hack/tools.py. get_forecast returns what each
action of the battery's list is forecast to earn on the delivery day this run
was started with, from Timestral's price forecast; the model can change neither
the series nor the day, so it sees no price after the evening before.
propose_action stores one action id from config/battery.toml, a reason and the
figures it relied on, as a pending proposal. A person then decides:
`python -m hack.decide`.

Each run is one Langfuse trace with two roles under it. The proposer is the
planner and has the tools: a generation per Mistral call, an observation per
tool call, and inside get_forecast a span for the Timestral forecast. The risk
checker, unless --no-critic, flags a proposal whose action loses money in the
low case. A rule makes that verdict (risk_verdict); a second Mistral call only
writes the note a person reads beside it. The verdict goes to the reviews
table, as the score critic_verdict on the trace, and beside the proposal in
hack.decide. It decides nothing and blocks nothing. A proposal made in the chat
gets the rule's verdict with the rule's own sentences, from the MCP server and
with no model call. The trace also carries what
the proposed action is forecast to earn, as the scores forecast_eur (the median
case) and low_case_eur. Every generation carries its cost (config/prices.toml),
so the trace has the cost of the run. The proposal row keeps the trace id.

A backtest runs the proposer alone: the flag is risk_verdict, with no call.

Needs MISTRAL_API_KEY in the environment or in .env.
"""
import argparse
import json
import os
import statistics
import sys
import time
import tomllib
from datetime import date, timedelta
from pathlib import Path

from langfuse import get_client, propagate_attributes
from mistralai.client import Mistral

from hack import catalogue, store, tools, tracing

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
1. Call get_forecast once to see what each action is forecast to earn on the delivery day.
2. Call propose_action with the forecast_id, one action id, a short reason, and the figures you relied on.

Quote figures exactly as get_forecast returned them. Never invent a figure.
"""


def system_prompt() -> str:
    """The task (config/actions.toml) and the battery's list of actions (config/battery.toml)."""
    actions = "\n".join(f"- {action_id}: {description}" for action_id, description in catalogue.actions().items())
    return SYSTEM_PROMPT.format(task=catalogue.task(), actions=actions)


def tool_definitions() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "get_forecast",
                "description": (
                    "What each action is forecast to earn on the delivery day, in euros, from the quantile "
                    "forecast of the day-ahead price: the median case, a low case (charging at the 90% quantile "
                    "and selling at the 10% quantile) and a high case (the other way round). Also the cheapest "
                    "and the dearest hours of the median forecast. Takes no arguments."
                ),
                "parameters": {"type": "object", "properties": {}},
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
                            "description": "The euro figures the proposal rests on, copied from get_forecast.",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "action_id": {"type": "string", "enum": list(catalogue.actions())},
                                    "case": {"type": "string", "enum": list(tools.CASES)},
                                    "value": {"type": "number", "description": "Euros, as returned."},
                                },
                                "required": ["action_id", "case", "value"],
                            },
                        },
                    },
                    "required": ["forecast_id", "action_id", "reason", "forecast_figures"],
                },
            },
        },
    ]


def run_agent(client: Mistral, series: str, day: date, effort: str | None = None,
              tags: tuple[str, ...] = (), critic: bool = False) -> dict:
    """One agent run for the delivery day `day`, as one Langfuse trace. Returns what loop() returns, plus the
    trace id, the risk checker's review (None without `critic`), the euros scored on the trace (None without a
    proposal) and what the run's model calls cost in dollars."""
    with propagate_attributes(trace_name="agent-run", tags=list(tags)), \
         get_client().start_as_current_observation(
             name="agent-run", as_type="agent",
             input={"series": series, "day": f"{day:%Y-%m-%d}", "effort": effort or "default"}) as root:
        with get_client().start_as_current_observation(name="proposer", as_type="agent") as proposer:
            result = loop(client, series, day, effort)
            proposer.update(output={"proposal_id": result["proposal_id"], "error": result["error"]})
        result["trace_id"] = tracing.current_trace_id()
        result["scores"] = score_euros(result["proposal_id"]) if result["proposal_id"] else None
        result["review"] = review(client, result["proposal_id"]) if critic and result["proposal_id"] else None
        calls = result["calls"] + ([result["review"]["call"]] if result["review"] else [])
        result["cost_usd"] = round(sum(call_cost(MODEL, c["prompt_tokens"], c["completion_tokens"]).get("total", 0)
                                       for c in calls), 6) if MODEL in PRICES else None
        root.update(
            output={"proposal_id": result["proposal_id"], "error": result["error"],
                    "action_id": (result["proposal"] or {}).get("action_id"), **(result["scores"] or {}),
                    "risk_checker": (result["review"] or {}).get("verdict"), "cost_usd": result["cost_usd"]},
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


RISK_CHECKER_PROMPT = """\
You are the risk checker. Another model has proposed one action for a battery on one delivery day, and a person \
will approve or reject it. You do not decide and you do not propose.

The verdict is already made, by a rule you cannot change: `concern` when the proposed action loses money in the \
low case, otherwise `agree`. The low case is charging at the high end of the price forecast's band and selling at \
the low end.

Write the note the person reads beside the verdict: one or two plain sentences they can act on. Say what the \
proposed action is forecast to earn in the median case and what it earns or loses in the low case. On a concern, \
also say how many of the other actions lose money in the low case too: `others` gives their number and names \
them. When `all_of_them` is true, say that the flag is about the day, whose cheap and dear hours are close \
together, and not about the choice between the actions. Do not recommend `hold` or any other action: the person \
decides. Copy figures as they are given, in euros. Do not calculate new ones.

Answer with a JSON object and nothing else: {"note": "one or two sentences"}.
"""


def shown_cases(proposal: dict) -> tuple[dict | None, dict]:
    """The proposed action's euros in the three cases, as the planner was shown them, and all it was shown.
    None for a proposal whose stored forecast does not show its action: one from before the battery."""
    forecast = store.get_forecast(proposal["forecast_id"])
    shown = forecast["shown"] if forecast else {}
    cases = next((action for action in shown.get("actions", []) if action["id"] == proposal["action_id"]), None)
    return ({case: cases[case] for case in tools.CASES} if cases else None), shown


def risk_verdict(cases: dict) -> str:
    """The risk checker's rule: a concern when the action loses money in the low case. `hold` earns 0 in every
    case and is never flagged."""
    return "concern" if cases["low"] < 0 else "agree"


def other_actions(shown: dict, action_id: str) -> dict:
    """The actions the planner could have proposed instead, `hold` apart: how many, and which of them lose
    money in the low case too. When all do, the flag says the day is thin, not that the choice is poor."""
    others = [action for action in shown["actions"] if action["id"] not in (action_id, "hold")]
    losing = [action["id"] for action in others if action["low"] < 0]
    return {"count": len(others), "lose_money_in_the_low_case": losing,
            "all_of_them": bool(others) and len(losing) == len(others)}


def rule_note(cases: dict, others: dict) -> str:
    """The rule's own sentences: the note when the model's cannot be had."""
    if cases["low"] >= 0:
        return f"Earns {cases['low']:,.2f} EUR in the low case and {cases['median']:,.2f} EUR in the median case."
    losing = len(others["lose_money_in_the_low_case"])
    note = (f"Loses money in the low case: {cases['low']:,.2f} EUR, against {cases['median']:,.2f} EUR in the "
            f"median case. So do {losing} of the {others['count']} other actions.")
    if others["all_of_them"]:
        note += " The flag is about the day, not about the choice between the actions."
    return note


def score_euros(proposal_id: str) -> dict | None:
    """What the proposed action is forecast to earn, as two scores on the proposal's trace: forecast_eur (the
    median case) and low_case_eur. Returns them, or None when the stored forecast does not show the action."""
    proposal = store.get_proposal(proposal_id)
    cases, _ = shown_cases(proposal)
    if cases is None:
        return None
    scores = {"forecast_eur": cases["median"], "low_case_eur": cases["low"]}
    if proposal["trace_id"]:
        for name, value in scores.items():
            get_client().create_score(trace_id=proposal["trace_id"], name=name, value=value, data_type="NUMERIC",
                                      comment=f"{proposal['action_id']}, euros", score_id=f"{name}-{proposal_id}")
    return scores


def answer_text(content) -> str:
    """The text of a model's answer. Large 4 answers with a list of chunks, its reasoning first: the reasoning
    is left out. "" when there is no text."""
    if isinstance(content, str):
        return content
    return "".join(chunk.text for chunk in content or [] if isinstance(getattr(chunk, "text", None), str))


def parse_note(text) -> str:
    """The note from the risk checker's answer, or "" when it cannot be read."""
    try:
        answer = json.loads(text)
    except (TypeError, ValueError):
        return ""
    note = answer.get("note") if isinstance(answer, dict) else None
    return note.strip() if isinstance(note, str) else ""


def review(client: Mistral | None, proposal_id: str) -> dict:
    """The risk checker. The rule decides the verdict; one Mistral call, with no tools, writes the note. Stores
    both, with the reviewer `risk_checker`, and scores the trace with the verdict.

    With no client the rule's own sentences are the note and no model is called: the MCP server reviews a
    chat's proposal that way. A failed or unreadable call leaves the same. The proposal stays pending either
    way: a flag blocks nothing."""
    proposal = store.get_proposal(proposal_id)
    cases, shown = shown_cases(proposal)
    call = {"seconds": 0.0, "prompt_tokens": 0, "completion_tokens": 0, "tool": None}
    if cases is None:  # nothing to apply the rule to, so the person looks twice
        verdict = {"verdict": "concern", "note": "The forecast this proposal rests on does not show what its "
                                                 "action earns, so the low case could not be checked."}
    else:
        others = other_actions(shown, proposal["action_id"])
        verdict = {"verdict": risk_verdict(cases), "note": rule_note(cases, others)}
    if cases is not None and client is not None:
        messages = [
            {"role": "system", "content": RISK_CHECKER_PROMPT},
            {"role": "user", "content": json.dumps({
                "day": shown.get("day"), "verdict": verdict["verdict"],
                "proposed": {"action_id": proposal["action_id"], **cases},
                "reason": proposal["reason"], "others": others})},
        ]
        started = time.monotonic()
        with get_client().start_as_current_observation(
                name="risk-checker", as_type="agent", input={"proposal_id": proposal_id, **verdict}) as checker, \
             get_client().start_as_current_observation(
                name="mistral-chat", as_type="generation", model=MODEL, input=messages,
                model_parameters={"reasoning_effort": "low", "response_format": "json_object"}) as generation:
            try:
                response = client.chat.complete(model=MODEL, messages=messages, reasoning_effort="low",
                                                response_format={"type": "json_object"}, timeout_ms=CALL_TIMEOUT_MS)
                text = response.choices[0].message.content
                call.update(prompt_tokens=response.usage.prompt_tokens,
                            completion_tokens=response.usage.completion_tokens)
                generation.update(output=text, usage_details={"input": call["prompt_tokens"],
                                                              "output": call["completion_tokens"]},
                                  **({"cost_details": call_cost(MODEL, call["prompt_tokens"],
                                                                call["completion_tokens"])}
                                     if MODEL in PRICES else {}))
                if parse_note(answer_text(text)):
                    verdict["note"] = parse_note(answer_text(text))
                else:
                    generation.update(level="WARNING", status_message="no note could be read: the rule's is kept")
            except Exception as error:  # the note failing must lose neither the verdict nor the proposal
                generation.update(level="ERROR", status_message=f"the note's call failed: {type(error).__name__}")
            checker.update(output=verdict)
        call["seconds"] = round(time.monotonic() - started, 2)
    store.review(proposal_id, "risk_checker", verdict["verdict"], verdict["note"])
    if proposal["trace_id"]:
        get_client().create_score(trace_id=proposal["trace_id"], name="critic_verdict", value=verdict["verdict"],
                                  data_type="CATEGORICAL", comment=verdict["note"] or None,
                                  score_id=f"critic-{proposal_id}")
    return {**verdict, "call": call}


def plain(message) -> dict:
    """A chat message as a dict, for the trace. The SDK returns its own objects."""
    return message if isinstance(message, dict) else message.model_dump(exclude_none=True)


def loop(client: Mistral, series: str, day: date, effort: str | None) -> dict:
    """The conversation. Returns the id of the pending proposal (or an error), with what each step took.

    `failed_call` is set when a request to Mistral failed, as against the
    model failing to produce a valid proposal: the first can be run again.
    """
    messages = [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": f"Series {series}. The delivery day is {day:%A %d %B %Y}. What do you propose?"},
    ]
    result = {"series": series, "day": f"{day:%Y-%m-%d}", "model": MODEL, "effort": effort or "default",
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
            output = tools.get_forecast(series, day)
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
    parser.add_argument("--series", default="PRICE_DE_LU")
    parser.add_argument("--day", type=date.fromisoformat, default=date(2026, 10, 15), metavar="YYYY-MM-DD",
                        help="the delivery day, Europe/Berlin; each further run goes back one day")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--effort", choices=EFFORTS, help="reasoning effort; omitted means the model's default")
    parser.add_argument("--tag", action="append", default=[], help="a tag for the Langfuse trace; may be repeated")
    parser.add_argument("--no-critic", action="store_true",
                        help="skip the risk checker's review: one Mistral call fewer")
    args = parser.parse_args()

    if not os.environ.get("MISTRAL_API_KEY"):
        print("ERROR: MISTRAL_API_KEY is not set.", file=sys.stderr)
        return 2
    client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
    store.init()

    results = []
    for run in range(args.runs):
        result = run_agent(client, args.series, args.day - timedelta(days=run), args.effort, tuple(args.tag),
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
