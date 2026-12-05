# Architecture

One page on how the parts fit. The README says how to start and use each of them.

The repo is a loop: a forecast is made from a series, a model proposes one action from a fixed list, a person
approves or rejects it, and an approved action is recorded as a dry run. Nothing else happens to the world.

```mermaid
flowchart TB
    chatter(["A person in the chat"])
    decider(["A person in a terminal"])
    librechat["LibreChat, port 3080<br>Agentic Data Stack, in Docker"]
    mistral{{"Mistral Large 4<br>the one outside service"}}

    subgraph ours["Our code, hack/, runs on the laptop"]
        agent["hack.agent<br>one agent run"]
        server["hack.server<br>MCP server, port 8765"]
        tools["hack.tools<br>get_forecast, propose_action, get_proposal"]
        decide["hack.decide<br>approve or reject"]
        store["hack.store<br>proposals and the gate"]
    end

    subgraph forecast["Forecast stack, in Docker"]
        clickhouse[("ClickHouse, port 8125<br>readings and the four tables")]
        timestral["Timestral model service, port 8091"]
    end

    langfuse["Langfuse, port 3000<br>Agentic Data Stack, in Docker"]

    chatter --> librechat
    librechat -->|"MCP"| server
    librechat -->|"asks"| mistral
    agent -->|"asks"| mistral
    server --> tools
    agent --> tools
    decider --> decide
    tools --> store
    decide --> store
    tools -->|"sql/forecast.sql"| clickhouse
    store --> clickhouse
    clickhouse -->|"aiForecast"| timestral
    ours -.->|"traces, and the decision as a score"| langfuse
```

## One pass through the loop

1. **The series** is in `hack.points`, in the forecast stack's ClickHouse: one row per reading. Eight series
   are loaded, level and discharge at four Rhine gauges. The example is the level at Kaub, `KAUB_W`, one
   reading every 15 minutes.
2. **A model calls `get_forecast`.** One query, `sql/forecast.sql`, hands the last 4,096 readings to Timestral
   through the SQL function `aiForecast` and returns, for each step ahead, the median, the 10% and 90% quantiles
   and the 1% and 99% tails. What the model was shown is kept in the table `forecasts`.
3. **The model calls `propose_action`** with an action id, a reason and the figures it relied on. The proposal is
   stored, as pending, only if the action is in `config/actions.toml` and every figure is one it was shown.
   Otherwise it is told why and may try again.
4. **The risk checker reviews it** (`hack.agent` only, unless `--no-critic`). A rule makes the verdict:
   `concern` when the proposed action loses money in the low case, else `agree`. A second Mistral call, with no
   tools, only writes the note a person reads beside it; if that call fails, the rule's own sentence is the
   note. The verdict is a row in `reviews` with the reviewer `risk_checker`, the score `critic_verdict` on the
   trace, and a line in `hack.decide`'s view. It decides nothing and blocks nothing. A backtest runs the
   proposer alone and takes the flag from the rule, `agent.risk_verdict`, with no call.
5. **A person decides** with `uv run python -m hack.decide`: list, show, then approve or reject. The decision is
   a row in `decisions`.
6. **An approved proposal runs as a dry run**: one row in `action_log` with a readable message.
7. **Langfuse has the trace** of the run: the roles `proposer` and `risk-checker` under the root `agent-run`,
   each generation with its tokens and its cost from `config/prices.toml`, what the proposed action is forecast
   to earn as the scores `forecast_eur` (median case) and `low_case_eur`, and the decision as the score
   `human_decision`. Stored forecasts name the model that made them (`forecasts.model`).

A model reaches the tools in one of two ways, and both end in the same three functions in `hack/tools.py`:

| | `hack.agent` | LibreChat |
| --- | --- | --- |
| Started by | `uv run python -m hack.agent` | a message in the chat at `http://localhost:3080` |
| Talks to Mistral | from our code, up to six model calls a run | from the LibreChat container |
| Reaches the tools | by calling them directly | over MCP, through `hack.server` |
| Is given | the task text | the tools and two sentences of instruction: no task text |
| Traced as | one trace per run | one trace per tool call, and LibreChat's own trace of the turn |

## What a model cannot do

- **Decide.** No tool approves, rejects or executes: not in `hack/tools.py`, not in the MCP server.
  `hack.decide` refuses when it is not run from a terminal.
- **Get past the gate.** The dry run is written by one SQL statement in `hack/store.py` that reads the
  `decisions` table. With no recorded approval it selects nothing, so nothing is logged.
- **Change the record.** The four tables (`forecasts`, `proposals`, `decisions`, `action_log`) are append-only.
  A proposal's status is worked out from them, not stored.
- **Reach anything outside.** An approved action is a row and a message. Every published port is on 127.0.0.1.

## Where to change what

| To change | Edit |
| --- | --- |
| The task the planner is given | `task` in `config/actions.toml` |
| The actions it may propose | the `[[action]]` entries of `config/battery.toml` |
| What each action costs at a given level (the Rhine backtest only; no prompt has it) | `config/costs.toml`; `PREREG.md` limits what it may be tuned on |
| The forecast query | `sql/forecast.sql`, called from `hack/forecast.py` |
| The forecast of every series at once, stored in `series_forecasts` | `sql/forecast_all.sql`, run by `uv run python -m hack.forecast_all` |
| What a Mistral call costs, for the cost per run | `config/prices.toml` |
| The risk checker's rule, and the instructions for its note | `risk_verdict` and `RISK_CHECKER_PROMPT` in `hack/agent.py` |
| What a model can call | `hack/tools.py`; the agent and the MCP server both wrap it |
| The tables and the gate | `sql/proposals.sql` and `hack/store.py` |
| What is traced | `hack/agent.py`, `hack/tools.py`, `hack/tracing.py` |
| The chat's model and its MCP servers | `config/librechat.yaml` |
| The stack's ports and wiring | `compose/stack.override.yml`; `vendor/` is never edited |

## Beside the loop

- **The backtest** (`hack/backtest.py`, `hack/policies.py`) replays the forecast and the agent over past days
  under `PREREG.md`. Its proposals go to a database of their own, `hack_backtest`, and `hack/cache.py` keeps
  forecasts and the agent's answers on disk.
- **There are two ClickHouse servers.** Ours is on port 8125 and has the forecast functions. The other, on
  8123, belongs to the Agentic Data Stack and holds Langfuse's data.
- **`hack/clickhouse.py` is the one way our code talks to ClickHouse**: SQL over HTTP. `HACK_DB` moves the
  proposal tables to another database; the series are always read from `hack`.
