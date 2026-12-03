# Handoff to Claude Code: Ahead of Time hackathon, flow test before the event

Written Thu 3 Dec 2026 from a planning session, for a Claude Code session started in a new, empty repo on Alex's Mac
(M1 Pro, 32 GB). It contains nothing private and can be copied into the repo as `HANDOFF.md`.

Read it all before acting. Items marked **verify** were not tested. Stop and ask at every **Alex decides**.

## 1. What this session is for

**Goal by Friday evening:** one complete run of the loop in section 3 on this laptop, with timings written down, in a
repo where Saturday's work is adding the idea and not fixing plumbing.

**Not the goal:** the product. The idea is not chosen yet. Keep everything specific to a domain behind three small
seams so it can be swapped on Saturday morning: a series loader, an action catalogue and a cost model.

## 2. The event

- "Ahead of Time", a hackathon by Mistral and ClickHouse. Saturday 5 December 2026, Paris.
- 09:00 doors, 09:45 opening and team matching, 10:30 technical kickoff and hacking, 13:00 lunch, 17:30 finalist
  demos, 18:30 awards. So about six and a half hours of building.
- Team so far: Alex and one teammate, who owns the pitch and the deck.
- Theme: forecast, then prescribe.
- The five rules, paraphrased from the event page:
  1. Use all four of Timestral, Mistral Large 4, ClickHouse and Langfuse. Anything else is a free choice.
  2. Timestral produces the forecasts. Agents decide what to do with them.
  3. Every agent run has a trace in Langfuse.
  4. Show one backtest on data the model has not seen.
  5. Nothing has an effect in the real world unless a human approves it.
- The hosts promise a starter kit that forecasts from SQL, ready-made datasets, and Mistral API and ClickHouse Cloud
  credits on the day. None of it has been released.
- Not published as of 3 Dec: judging criteria, prizes, team size, what the datasets are, whether prior work is
  allowed. Alex is asking the hosts (section 8).

## 3. The loop to prove

```text
a series stored in ClickHouse
  -> Timestral forecast called from SQL (21 quantiles per future step)
  -> an agent on Mistral Large 4 reads the forecast and proposes ONE action from a fixed catalogue
  -> the proposal is stored as "pending"
  -> a human approves or rejects it
  -> if approved, the action runs as a dry run and is recorded
  -> Langfuse holds one trace per agent run: the forecast step, the model calls, the tool calls,
     the human decision and, later, a score for how it turned out

backtest: replay past cut-off dates over a held-back period.
  layer 1: Timestral against a naive baseline
  layer 2: the agent's decisions against a default policy and against perfect hindsight
```

## 4. What exists already

Read on 3 Dec from the public repos and docs. Nothing below has been run on this machine.

### 4.1 ClickHouse's forecast repo

<https://github.com/clickhouse/clickhouse-timeseries-ai>, HEAD `8ea3402` (16 Nov 2026). Public, three commits. The
hosts have **not** said this is the starter kit. Treat it as the nearest thing available.

- Start with Timestral: `TIMESERIES_MODEL=timestral-209m docker compose up --build -d --wait --wait-timeout 1200`,
  or set `TIMESERIES_MODEL` in `.env`. The first start builds the image and downloads the weights and can take up to
  20 minutes. The README suggests about 8 GB of memory. CPU only.
- Published on loopback: model service `8091`, ClickHouse HTTP `8125`.
- SQL functions: `aiForecast(values, horizon)`, `aiForecastMultivariate(targets, horizon, past_covariates,
  future_covariates)`, `aiDetectAnomalies(values, options_json)`. Helpers that make no model call:
  `aiForecastQuantile(point, level)` and `aiForecastInterval(point, coverage)`.
- `values` is `Array(Float64)`, `horizon` is `UInt32`. The result is one tuple per future step:
  `(expected, lower_bound, upper_bound, quantiles)`. `expected` is the median, the bounds are q10 and q90. With
  Timestral, `quantiles` holds 21 levels: q1, q5, q10 to q90 in steps of five, q95, q99. Intervals of 90% and 98%
  work. A 95% interval is rejected because q2.5 and q97.5 do not exist.
- The model receives numbers, not timestamps. SQL has to do the ordering, regular sampling and gap filling.
- Limits that matter for a backtest: one model call at a time (a concurrent call gets a 429), the SQL function waits
  at most 190 seconds per request, and responses over 4 MiB are rejected. For bulk replays, call the HTTP API or the
  Python package directly (4.4).
- HTTP: `POST /v1/timeseries/forecast` on port 8091 with a bearer key (default `local-evaluation-only`). The `model`
  field must be `timestral-209m`.
- The repo also supports Google's TimesFM 3.0, whose weights are non-commercial. Do not select it.
- Examples in `examples/`, smoke tests in `tests/`.

### 4.2 Agentic Data Stack

<https://github.com/ClickHouse/agentic-data-stack>, HEAD `8da0a6b` (30 Oct 2026). LibreChat (chat UI with agents
and MCP), a ClickHouse MCP server, Langfuse, and the databases behind them.

- Start: `./scripts/prepare-demo.sh` (interactive: writes `.env`, asks for provider keys and whether traces go to
  the local Langfuse or a remote one), then `docker compose up -d`.
- Ports: LibreChat `3080`, admin panel `3081`, Langfuse `3000`, ClickHouse `8123` and `9000`, MCP server `8000`,
  MinIO `9090` and `9091`, Postgres `5432` and `5433`, MongoDB `27017`, Redis `6379`, Meilisearch `7700`.
  No clash with 4.1.
- Gaps found by reading the files, not yet tried:
  1. **No Mistral endpoint.** `librechat.yaml` enables `openAI`, `anthropic` and `google` only. Mistral needs a
     custom endpoint: `apiKey: ${MISTRAL_API_KEY}`, `baseURL: https://api.mistral.ai/v1`, an explicit model list.
     The Mistral block in `librechat.example.yaml` is stale (old model names) and warns that `stop`, `user`,
     `frequency_penalty` and `presence_penalty` must be listed in `dropParams` or the API answers 422.
     `MISTRAL_API_KEY` is not in the generated `.env`. **Verify** that LibreChat's agents can use a custom-endpoint
     model with MCP tools.
  2. **The chat cannot reach the forecast functions.** The MCP server (`mcp/clickhouse` image) points at this
     stack's own ClickHouse (service `clickhouse`, port 8123), which is also where Langfuse keeps its data. The
     forecast functions live in the ClickHouse of 4.1, in another Compose project. Register our own MCP server
     (milestone M3) under `mcpServers` in `librechat.yaml` (`type: streamable-http`, a `url` the LibreChat container
     can reach, a `timeout`).
  3. **MCP timeout is 60 seconds** in `librechat.yaml`. A slow forecast or model call can exceed it.
  4. **Langfuse (`3000`) and MinIO (`9090`) are published on all interfaces.** Bind them to `127.0.0.1` with an
     override before using a shared network.
  5. Keys for our own tracing code are in the generated `.env`: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`,
     `LANGFUSE_BASE_URL`. From the host the base URL is `http://localhost:3000`.

### 4.3 Mistral Large 4

- Model ID `mistral-large-4` (alias `mistral-large-4-0`), from a third-party guide and Mistral's changelog.
  Do not use `mistral-large-latest`: Mistral's function-calling page still shows it beside Large 3. **Verify** with
  one call.
- Python SDK `mistralai`, chat completions with tools. A reasoning-effort setting reportedly exists. **Verify.**
- Latency warning: another participant's public repo recorded 218 seconds for a single Large 4 call. Cause unknown.
  Measure before designing around it (M2).
- Alex has an API key. Host credits arrive on the day, so keep spending before then to small tests.

### 4.4 Timestral

- Released 15 Oct 2026. Sizes 5M, 28M, 123M and 209M on Hugging Face under `mistralai/`. Runs on CPU. Modified MIT
  licence. Context up to 32,768 steps. Accepts covariates (past-only, known-future, categorical).
- Direct Python use, for bulk backtests outside SQL: `pip install git+https://github.com/mistralai/timestral.git`,
  Python 3.10+, PyTorch 2.4+. `TimestralForecaster.from_pretrained("mistralai/Timestral-209M")`, then
  `.forecast(context, prediction_length=...)`, with the median and quantiles on the result. From press write-ups and
  the model card as read on 2 Dec. **Verify** against the repo.
- Weights are roughly 21 MB, 111 MB, 490 MB and 840 MB by size.

### 4.5 Langfuse

- The Python SDK is built on OpenTelemetry and has an `@observe` decorator. Short scripts must flush before they
  exit. The SDK changes often, so read the current docs for exact calls.
- Each agent run must show: one trace; a span for the forecast call with model, horizon and a summary of the result
  (it is not an LLM call, so nothing traces it automatically); a generation per Mistral call; the tool calls; the
  human decision; and room for a score added later.

## 5. Milestones

In this order. Each one retires a rule. Suggested pace: M0 to M2 on Thursday evening, M3 to M5 on Friday, M6 only
if there is time.

### M0. Repo and environment

- Check Docker (Desktop or OrbStack) and its memory allowance (16 GB if possible), `uv`, Python 3.11 or newer.
  Ask before installing anything system-wide.
- Skeleton: Python with `uv`, `.env.example` with names only, `.gitignore` covering `.env`, `docs/timings.md`,
  `docs/prep-log.md`.
- Bring both upstream repos in pinned to the commits above and unmodified (submodules or a scripted clone into
  `vendor/`). Customise with override files and copies, never by editing them in place.
- **Done when** a fresh clone plus the README brings everything up.

### M1. Forecast from SQL (rule 2, first half)

- Start 4.1 with Timestral. Run its three examples and its smoke tests.
- Load a real series (section 7) into a table. Forecast it from SQL and read back the median, q10, q90 and one tail.
- Record the first-start time, and the time per forecast for contexts near 512, 4,096 and 16,384 steps at horizons
  of 24 and 96.
- **Done when** one SQL query returns a quantile forecast for a real series.

### M2. Mistral Large 4 decides (rule 2, second half)

- The smallest agent loop that works, in Python: a system prompt holding the action catalogue, one tool that fetches
  a forecast, one tool that submits a proposal. The proposal is structured: one action id from the catalogue, the
  reason, and the forecast figures it relied on.
- Time five calls. Try a lower reasoning effort if the setting exists. Set explicit timeouts.
- **Done when** the model returns a valid proposal for a given forecast and the timings are in `docs/timings.md`.
- **Alex decides** how many agent calls the backtest can afford if the median call takes more than about 30 seconds.

### M3. Our own MCP server with an approval gate (rule 5)

- Tools for the agent: `get_forecast`, `propose_action` (writes a row with status `pending`), `get_proposal`.
- The decision is a human act the model cannot perform. Do not give the agent a tool that approves. Approval comes
  through a separate path (a command, a small page, or an MCP feature that asks the person directly) and records who
  decided and when.
- Only an approved proposal can be executed, and executing means a dry run written to a log table. No outbound side
  effects of any kind.
- Keep proposals, decisions and the action log in ClickHouse tables, in the same database as the series.
- **Done when** a test proves a proposal cannot execute without a recorded human decision.

### M4. Tracing (rule 3)

- One trace per agent run with everything listed in 4.5. Store the trace id on the proposal row. When the human
  decides, attach the decision to the trace. Leave a way to add an outcome score afterwards.
- Start with the local Langfuse from 4.2. Keep the switch to Langfuse Cloud a matter of environment variables.
- **Done when** one trace in the Langfuse UI shows the forecast span, the generations, the tool calls and the
  decision.

### M5. Backtest harness (rule 4)

- Before anything runs on the held-back period, write and commit `PREREG.md`: the series, how cut-off dates are
  chosen, horizons, metrics, baselines, the decision rule, the cost model and the held-back window.
- "Unseen" has two meanings and both apply. The data is dated after Timestral's release, so 16 Oct 2026 onward. And
  we have not used it to tune prompts, thresholds or anything else. Develop on data up to 15 Oct only.
- Layer 1, the forecast: rolling origins over the held-back period. Timestral against "tomorrow equals today", plus
  a seasonal naive baseline if the series has a season. Report error per horizon, pinball loss, and how often the
  80% interval contained the outcome.
- Layer 2, the decision: replay three policies (the default, the agent, perfect hindsight). Report the cost under
  each and the share of the achievable gain the agent captured, net of false alarms.
- Agent calls are slow and cost money. Run layer 1 at every origin and the agent on a sample if needed. Cache model
  responses. Trace every backtest run and tag it `backtest`.
- **Done when** one command prints a table with the baseline, Timestral and the three policies.
- If Timestral does not beat "tomorrow equals today" on this series, write that down plainly. Finding that out
  before Saturday is the point of this milestone.

### M6. Chat surface (after M1 to M5)

- Add Mistral Large 4 to LibreChat as a custom endpoint, register our MCP server, and confirm LibreChat's own runs
  reach the same Langfuse project.
- **Alex decides** whether LibreChat is the demo surface or a single plain page is enough.

## 6. Working rules

- **Prior work.** Nobody knows yet whether it is allowed. Keep what is built before the event generic: plumbing,
  harness, tests. Do not build the idea's product logic or a demo UI before the hosts answer. List everything built
  before the event, with dates, in `docs/prep-log.md`, and tag the last commit before Saturday 10:30 as `pre-event`.
  Write notes good enough to rebuild from an empty repo in an hour if the hosts say no.
- **No real-world effects.** No emails, webhooks, orders or posts. Dry runs only.
- **Secrets** stay in `.env` and are never committed.
- **Loopback only** for every published port.
- **Offline-capable.** Images, weights and data cached, so that only the Mistral calls need the network.
- **Small and legible.** Two people must be able to change any part of it at 15:00 on Saturday.
- **Do not emulate platforms we do not have.** No fake planning or ordering system. An approved action lands in a
  table and a readable message, and the demo says so.
- **Do not copy code from other participants' repos.**
- Trust current documentation over this file for exact SDK calls.
- Write every timing and every surprise into `docs/timings.md`.
- Ask Alex before installing system software, spending more than a few euros on API calls, making the repo public,
  or changing a decision recorded here.

## 7. The test series (a default; Alex decides)

The idea is undecided. For the flow test, use the Rhine water level at Kaub, the leading candidate.

- **Why this one:** free official data; a real decision attached (barge operators publish low-water surcharges in
  bands by the Kaub level, read at 05:00 on the loading day); and real movement after 15 Oct (58 cm on 29 Oct,
  198 cm on 27 Nov, 106 cm and falling on 3 Dec).
- **Source:** PEGELONLINE, the REST API of the German waterways administration (WSV). No key. It serves about the
  last 30 days per station. Endpoint from memory, so **verify** against the OpenAPI description at
  <https://pegel-online.api.bund.dev>:
  `https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations/KAUB/W/measurements.json?start=P30D`
- **Pull today and every day after.** The 30-day window no longer reaches back to 16 Oct, and each day lost is
  fine-grained history that cannot be fetched later. The station's page offers a long download back to 2000
  (resolution unconfirmed, possibly daily values) for the earlier part.
- **Covariates to try second:** gauges upstream of Kaub (Maxau, Worms, Mainz) should lead it by hours to days.
  Start with Kaub alone.
- **Decision for the flow test:** load today or wait N days, with the published surcharge per band as the cost.
  Put the band table in a config file. Alex has the real figures in his notes. Do not write them from memory.
- Check the data's terms of use and note them in the README.

If Alex picks another idea, only this section changes.

## 8. Open with the hosts

Do not assume an answer to any of these: whether prior work is allowed; team size; what the datasets are and whether
we may bring our own; whether the kit is the repo in 4.1, and whether it runs locally or on ClickHouse Cloud; whether
"the model" in the backtest rule means Timestral or the whole system; whether a dry run behind an approval step
satisfies rule 5; demo length and submission format.

## 9. What to hand back

- `docs/timings.md`, filled in.
- What broke and how it was fixed.
- What is left for Saturday, in order.
- Five lines Alex can paste into his own notes.
