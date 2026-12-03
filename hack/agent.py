"""The smallest agent loop: Mistral Large 4 reads a forecast and proposes one action.

    uv run python -m hack.agent
    uv run python -m hack.agent --runs 5 --effort low

The model has two tools. get_forecast returns Timestral's forecast for the
series and the time this run was started with; the model can change neither,
so it cannot look past `asof`. submit_proposal hands back one action id from
config/actions.toml, a reason and the forecast figures it relied on. Nothing
here approves or executes anything.

Needs MISTRAL_API_KEY in the environment.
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

from mistralai.client import Mistral

from hack.forecast import QUANTILES, fetch_forecast, last_reading

ROOT = Path(__file__).resolve().parent.parent

# Pinned. mistral-large-latest is an alias and will move to the next model.
MODEL = "mistral-large-4"
EFFORTS = ("low", "medium", "high")  # what Large 4 accepts; it uses high when none is sent

CALL_TIMEOUT_MS = 120_000  # one HTTP request to Mistral; the SDK does not retry unless told to
MAX_TURNS = 6
STEP_S = 900  # seconds between readings
EVERY_HOURS = 6  # the model sees one forecast row per this many hours
MAX_HORIZON_HOURS = 64  # the model service forecasts at most 256 steps

SYSTEM_PROMPT = """\
You advise on one operational decision. You never act: you propose one action, and a person approves or rejects it.

Task:
{task}

Actions you may propose. Choose exactly one id:
{actions}

How to work:
1. Call get_forecast once to see the quantile forecast.
2. Call submit_proposal with one action id, a short reason, and the forecast figures you relied on.

Quote figures exactly as get_forecast returned them. Never invent a figure.
"""


def load_config() -> dict:
    return tomllib.loads((ROOT / "config" / "actions.toml").read_text())


def tool_definitions(action_ids: list[str]) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "get_forecast",
                "description": (
                    "Quantile forecast of the series from now on, one row every "
                    f"{EVERY_HOURS} hours: median, q10, q90, q01, q99. Times are UTC."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "horizon_hours": {
                            "type": "integer",
                            "minimum": EVERY_HOURS,
                            "maximum": MAX_HORIZON_HOURS,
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
                "name": "submit_proposal",
                "description": "Propose one action for a person to approve or reject. Call once, after get_forecast.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action_id": {"type": "string", "enum": action_ids},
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
                    "required": ["action_id", "reason", "forecast_figures"],
                },
            },
        },
    ]


def check_proposal(args: dict, action_ids: list[str], seen: dict) -> list[str]:
    """Why a proposal is not acceptable. An empty list means it is valid."""
    if not seen:
        return ["call get_forecast before submit_proposal"]
    problems = []
    if args.get("action_id") not in action_ids:
        problems.append(f"action_id must be one of {action_ids}")
    if not str(args.get("reason", "")).strip():
        problems.append("reason is empty")
    figures = args.get("forecast_figures")
    if not isinstance(figures, list) or not figures:
        problems.append("forecast_figures needs at least one figure")
        return problems
    for figure in figures:
        key = (figure.get("ts"), figure.get("quantile")) if isinstance(figure, dict) else None
        if key not in seen:
            problems.append(f"{figure} is not a row and quantile that get_forecast returned")
        elif not isinstance(figure.get("value"), (int, float)) or abs(figure["value"] - seen[key]) > 0.05:
            problems.append(f"{figure}: get_forecast returned {seen[key]}")
    return problems


def run_agent(client: Mistral, series: str, asof: datetime, effort: str | None = None) -> dict:
    """One agent run. Returns the proposal (or an error), with what each step took."""
    config = load_config()
    action_ids = [action["id"] for action in config["action"]]
    actions = "\n".join(f"- {action['id']}: {action['description']}" for action in config["action"])
    latest = last_reading(series, asof)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(task=config["task"].strip(), actions=actions)},
        {
            "role": "user",
            "content": f"Series {series}. It is {asof:%Y-%m-%d %H:%M} UTC. "
            f"The last reading is {latest['value']:g} at {latest['ts']} UTC. What do you propose?",
        },
    ]
    result = {"series": series, "asof": f"{asof:%Y-%m-%d %H:%M:%S}", "model": MODEL, "effort": effort or "default",
              "proposal": None, "error": None, "rejected": [], "calls": [], "forecast_s": 0.0}
    seen: dict = {}  # (ts, quantile) -> value, for every figure the model was shown
    started = time.monotonic()

    for _ in range(MAX_TURNS):
        call_started = time.monotonic()
        try:
            response = client.chat.complete(
                model=MODEL,
                messages=messages,
                tools=tool_definitions(action_ids),
                tool_choice="any",  # every turn must be a tool call
                parallel_tool_calls=False,
                timeout_ms=CALL_TIMEOUT_MS,
                **({"reasoning_effort": effort} if effort else {}),
            )
        except Exception as error:  # timeout, network, API refusal: the run fails, loudly
            result["error"] = f"{type(error).__name__}: {str(error)[:300]}"
            break
        message = response.choices[0].message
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
            hours = args.get("horizon_hours")
            if not isinstance(hours, int) or not EVERY_HOURS <= hours <= MAX_HORIZON_HOURS:
                output = {"error": f"horizon_hours must be an integer from {EVERY_HOURS} to {MAX_HORIZON_HOURS}"}
            else:
                forecast_started = time.monotonic()
                rows = fetch_forecast(series, asof, horizon=hours * 3600 // STEP_S, step_s=STEP_S)
                result["forecast_s"] += round(time.monotonic() - forecast_started, 2)
                per_row = EVERY_HOURS * 3600 // STEP_S
                shown = [row for row in rows if row["step"] % per_row == 0 or row["step"] == len(rows)]
                seen[(latest["ts"], "observed")] = latest["value"]
                for row in shown:
                    seen.update({(row["ts"], q): row[q] for q in QUANTILES})
                output = {"series": series, "last_reading": latest,
                          "forecast": [{k: v for k, v in row.items() if k != "step"} for row in shown]}
        elif tool_call.function.name == "submit_proposal":
            problems = check_proposal(args, action_ids, seen)
            if not problems:
                result["proposal"] = args
                break
            result["rejected"].append(problems)  # the model sees why and may try again
            output = {"error": "proposal rejected", "problems": problems}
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
    args = parser.parse_args()

    if not os.environ.get("MISTRAL_API_KEY"):
        print("ERROR: MISTRAL_API_KEY is not set.", file=sys.stderr)
        return 2
    client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
    asof = datetime.fromisoformat(args.asof)

    results = []
    for run in range(args.runs):
        result = run_agent(client, args.series, asof - timedelta(days=run), args.effort)
        results.append(result)
        print(json.dumps(result, indent=2))

    good = [r for r in results if r["proposal"]]
    call_times = [call["seconds"] for r in results for call in r["calls"]]
    print(f"\n{len(good)} of {len(results)} runs gave a valid proposal, effort {args.effort or 'default'}")
    if call_times:
        print(f"model call: median {statistics.median(call_times):.2f} s, max {max(call_times):.2f} s, n {len(call_times)}")
    if good:
        totals = [r["total_s"] for r in good]
        print(f"whole run:  median {statistics.median(totals):.2f} s, max {max(totals):.2f} s")
    return 0 if len(good) == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
