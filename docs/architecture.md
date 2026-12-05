# Architecture

One page on how the parts fit. The README says how to start and use each of them.

The repo is a loop: a forecast of tomorrow's day-ahead electricity prices is made, an agent proposes one action
for a battery from a fixed list, a person approves or rejects it, and an approved action is recorded as a dry
run. Nothing else happens to the world.

```mermaid
flowchart TB
    asker(["A person in the chat"])
    approver(["A person who approves"])
    energy[/"Energy-Charts<br>public day-ahead prices"/]
    mistral{{"Mistral Large 4<br>the one model service outside the laptop"}}

    subgraph agents["The three agents, all Mistral Large 4"]
        planner["1. Planner<br>in hack.agent<br>tools: get_forecast, propose_action"]
        critic["2. Critic<br>in hack.agent, after the planner<br>no tools"]
        chat["3. Chat agent<br>in LibreChat, port 3080, in Docker<br>our three tools, over MCP"]
    end

    subgraph ours["Our code, on the laptop"]
        loader["scripts/pull_prices.py<br>scripts/load_prices.py"]
        server["hack.server<br>MCP server, port 8765"]
        tools["hack.tools<br>get_forecast, propose_action, get_proposal"]
        prices["hack.price_forecast<br>one forecast per delivery day"]
        battery["hack.battery, config/battery.toml<br>five actions and what each earns"]
        store["hack.store<br>proposals and the gate"]
        decide["hack.decide<br>approve or reject, in a terminal"]
        console["hack.console, port 8770<br>not on main yet"]
        backtest["hack.backtest_prices<br>euros for each policy, beside the loop"]
    end

    subgraph forecast["Forecast stack, in Docker"]
        clickhouse[("ClickHouse, port 8125<br>hack.points, forecast_steps<br>and the proposal tables")]
        timestral["Timestral model service, port 8091<br>a forecast model, not an agent"]
    end

    langfuse["Langfuse, port 3000<br>Agentic Data Stack, in Docker"]

    energy --> loader
    loader -->|"PRICE_DE_LU, PRICE_FR"| clickhouse
    asker --> chat
    agents -->|"every model call"| mistral
    planner -->|"calls them directly"| tools
    planner -.->|"its stored proposal"| critic
    chat -->|"MCP"| server
    server --> tools
    critic -->|"reads the proposal, writes its review"| store
    tools --> prices
    tools --> battery
    tools --> store
    prices -->|"sql/forecast_weather.sql"| clickhouse
    store --> clickhouse
    clickhouse -->|"aiForecastMultivariate"| timestral
    approver --> decide
    decide --> store
    approver -.-> console
    console -.-> store
    backtest --> battery
    backtest --> prices
    agents -.->|"a trace per run, or per turn of the chat"| langfuse
    ours -.->|"tool calls, and the decision as a score"| langfuse

    style agents stroke-width:3px
    style console stroke-dasharray: 5 5
```

## The agents: three

There are three agents, and all three are Mistral Large 4 (`mistral-large-4`, named in `hack/agent.py` and in
`config/librechat.yaml`). Two run in our code, one after the other in a run of `hack.agent`. The third is the
chat's. No agent calls another, and none can approve, reject or execute.

| | Agent | Where it runs | Model calls | Tools | What it leaves |
| --- | --- | --- | --- | --- | --- |
| 1 | **Planner**, `proposer` in the code and in the trace | `hack.agent` | Two when its first proposal is valid, six at most. Every call must be a tool call | `get_forecast`, `propose_action` | One pending proposal |
| 2 | **Critic**, the loop's risk checker | `hack.agent`, after the planner, unless `--no-critic` | One | None | `agree` or `concern` with a note, in `reviews` and beside the proposal. Step 4 below says how the verdict is made |
| 3 | **Chat agent** | The LibreChat container | As many as the conversation takes | `get_forecast`, `propose_action`, `get_proposal`, over MCP through `hack.server` | An answer in the chat, and a pending proposal if it files one |

- **A run of `hack.agent` is agents 1 and 2**: three model calls when the first proposal is valid, in one trace
  that carries the cost of the run.
- **The chat agent's proposal gets the rule's flag and no model's note.** `hack.server` stores the risk
  checker's verdict with the rule's own sentences when the proposal is made, hands it back to the chat as
  `risk_check`, and calls no model: it holds no Mistral key. Each of the chat's tool calls is a trace of its
  own. The table further down has the other differences.
- **Where tomorrow cannot be forecast, the chat is shown the newest stored day.** A ClickHouse without
  `aiForecast`, as the remote one, only reads forecasts made elsewhere. With no day asked for, `hack.server`
  answers for the newest delivery day that has one and says so in a note.
- **`config/librechat.yaml` also lists the stack's two ClickHouse MCP servers.** They are the stack's, not ours:
  the local one reaches the stack's own ClickHouse, which holds Langfuse's data and none of our tables.

What is not an agent:

- **Timestral** is a forecast model: prices in, quantiles out, called from SQL. It reads no text and has no tools.
- **`hack.server` and `hack.tools`** serve the tools. Neither has a model of its own.
- **The backtest's policies.** Naive, forecast only and perfect hindsight are arithmetic in
  `hack/backtest_prices.py`. The fourth policy, the agent, is the planner run alone, as the Rhine backtest ran
  it; its row in the prices table is not there yet.
- **The two people.** One asks in the chat, one approves. `hack.decide`, and the console when it lands, are
  theirs alone.

## One pass through the loop

1. **The series** is in `hack.points`, in the forecast stack's ClickHouse: one row per reading. The loop reads
   `PRICE_DE_LU`, the day-ahead price of Germany-Luxembourg in EUR/MWh, one price every 15 minutes, in UTC.
   `scripts/pull_prices.py` downloads it from Energy-Charts and `scripts/load_prices.py` loads it, with France
   (`PRICE_FR`), up to 15 October 2026: later prices are held back until `PREREG-PRICES.md` is in force. The
   Rhine gauges and the Texas load are still in the table from earlier ideas. The loop does not read them.
2. **A model calls `get_forecast`** for a delivery day, a local day in Europe/Berlin. `hack.price_forecast` hands
   the last 4,096 prices before that day to Timestral through the SQL function `aiForecastMultivariate`
   (`sql/forecast_weather.sql`, with no weather series) and keeps the answer in `forecast_steps`: one row per
   quarter-hour of the day, with the median, the 10% and 90% quantiles and the 1% and 99% tails. A day that is
   already there is read, not made again. `hack.battery` turns the rows into euros: what each of the five
   actions in `config/battery.toml` is forecast to earn in a median, a low and a high case. The model is shown
   those figures and the cheapest and the dearest stretch of the day, not the rows. What it was shown is kept in
   the table `forecasts`, with the rows beside it for the console.
3. **The model calls `propose_action`** with an action id, a reason and the figures it relied on. The proposal is
   stored, as pending, only if the action is in `config/battery.toml` and every figure is one it was shown.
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
   `human_decision`. Once the delivery day's prices are loaded, `uv run python -m hack.score` adds what the
   action earned at them as the score `realised_eur`. Stored forecasts name the model that made them (`forecasts.model`): the name is read from the forecast's rows,
   so one made on a laptop and loaded into a ClickHouse without `aiForecast` says `timestral-209m-local`.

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
| The battery's figures: energy, power, efficiency | `[battery]` in `config/battery.toml`; `hack/battery.py` does the arithmetic |
| What an agent is shown of a delivery day | `get_forecast` in `hack/tools.py` |
| The price forecast of a delivery day | `hack/price_forecast.py`, with `sql/forecast_weather.sql` and `sql/forecast_steps.sql` |
| Which prices are downloaded and loaded | `scripts/pull_prices.py` and `scripts/load_prices.py` |
| What the prices backtest measures | `hack/backtest_prices.py`; `PREREG-PRICES.md` limits what it may be tuned on |

## Beside the loop

- **The prices backtest** (`hack/backtest_prices.py`) is what the battery would have earned on `PRICE_DE_LU`
  under each policy: every action taken every day, the naive one, forecast only and perfect hindsight, with
  the best free pair of windows as a ceiling. It makes no call to Mistral: the agent's row is not there yet.
  `PREREG-PRICES.md` is its pre-registration, a draft: `--held-back` refuses until it is in force.
- **The Rhine backtest** (`hack/backtest.py`, `hack/policies.py`) stays as it ran on Friday under `PREREG.md`.
  Its proposals went to a database of their own, `hack_backtest`, and `hack/cache.py` keeps its forecasts and
  the agent's answers on disk.
- **`hack/forecast_all.py` and `hack/coldsnap.py`** are earlier looks, at every series at once and at the Texas
  load. Nothing in the loop calls them.
- **There are two ClickHouse servers.** Ours is on port 8125 and has the forecast functions. The other, on
  8123, belongs to the Agentic Data Stack and holds Langfuse's data.
- **`hack/clickhouse.py` is the one way our code talks to ClickHouse**: SQL over HTTP. `HACK_DB` moves the
  proposal tables to another database; the series are always read from `hack`, and so are the stored price
  forecasts. `CLICKHOUSE_URL` points it at ClickHouse Cloud, which has no forecast function: forecasts made
  on a laptop are stored there with `uv run python -m hack.price_forecast --load-local`.
