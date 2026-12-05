# Timings and surprises

Every timing and every surprise goes here, newest milestone last. Machine: MacBook Pro M1 Pro, 32 GB, Docker
Desktop 4.42 with 10 CPUs and 16 GB.

## M0. Repo and environment (Thursday 3 December 2026)

### Timings

| What | Time | Notes |
| --- | --- | --- |
| `scripts/bootstrap.sh`, both clones | about 5 s | home fibre |
| Forecast stack, first start | 76 s | builds two images, downloads Timestral-209M; upstream warns of up to 20 minutes |
| Agentic Data Stack, first start | 170 s | pulls 14 images |
| Langfuse answering after start | 9 s | |
| LibreChat answering after start | under 5 s | |
| `scripts/up.sh`, cold, end to end | 4 min 15 s | 20:57:28 to 21:01:43 |
| `scripts/up.sh` from a scratch clone, images cached | 84 s | the M0 done-test: empty volumes, weights downloaded again; forecast 43 s, stack 23 s, Langfuse 15 s |
| `scripts/up.sh` in this repo, images cached, empty volumes | 68 s | forecast 33 s, stack 23 s, Langfuse 11 s |

M0 done-test, 21:03 to 21:05: both stacks torn down with their volumes, the repo cloned to an empty folder,
`./scripts/up.sh` then `./scripts/check.sh` there. All seven checks passed. A restart that keeps the volumes was
not timed.

Memory in use with both stacks idle: about 6.2 GiB of 15.6 GiB. The largest are Langfuse web (1.7 GiB), the
Timestral model service (1.1 GiB), the Langfuse worker (0.9 GiB) and the forecast ClickHouse (0.7 GiB). The old
7.7 GiB limit would have left almost nothing for forecasting.

### Surprises

1. **Ports.** HANDOFF 4.2 says the two stacks do not clash with each other, which holds. But 3000, 8000 and 9090
   are common defaults: on this laptop a Grafana, an API server and a Prometheus from another project held all
   three. Check for port holders before `up.sh` on any new machine.
2. **Docker memory.** The Docker VM had 7.7 GiB. After moving the slider and pressing "Apply & restart" the engine
   still reported 7.7 GiB; the new limit applied only after Docker Desktop was quit and started again.
   `docker desktop restart` stopped Docker and then hung without starting it. `docker info` now reports 15.6 GiB.
3. **Four services publish on all interfaces, not two.** HANDOFF 4.2 names Langfuse (3000) and MinIO (9090).
   LibreChat (3080) and the admin panel (3081) do the same. `compose/stack.override.yml` rebinds all four. Compose
   appends `ports` lists when merging, so the override needs `ports: !override`.
4. **A shell `OPENAI_API_KEY` leaks into the stack.** `librechat-compose.yml` passes `${OPENAI_API_KEY:-}` to the
   `rag_api` container, and Compose prefers shell variables to the project's `.env`. With the key set in the
   shell, the real key went into a third-party `:latest` image. `scripts/lib.sh` unsets every name the stack's
   `.env` defines before calling Compose.
5. **`prepare-demo.sh` is not needed.** Its prompts cover only OpenAI, Anthropic and Google keys and the choice
   of local or remote Langfuse. `generate-env.sh` runs unattended and writes everything the stack needs,
   including `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL`.
6. **Default login is `admin@admin.com` / `password`.** `up.sh` sets a random password instead; it is in
   `vendor/agentic-data-stack/.env` as `LANGFUSE_INIT_USER_PASSWORD`.
7. **The forecast repo defaults to TimesFM**, whose weights are non-commercial. A bare `docker compose up` there
   downloads and serves it. `scripts/lib.sh` always sets `TIMESERIES_MODEL` and refuses anything but Timestral.
8. **Six stack images have floating tags**: `librechat:latest`, `librechat-rag-api-dev-lite:latest`,
   `librechat-admin-panel:latest`, `mcp/clickhouse`, `cgr.dev/chainguard/minio` and `langfuse:4`. A pull on
   Saturday can bring different code from today's. Do not pull at the venue; the digests pulled today are below.
9. **Default `python3` on this Mac is 3.15.** The project is pinned to 3.12, which is also what the forecast
   repo's image uses.
10. **A regenerated `.env` breaks the stack against old volumes.** The databases keep the passwords they were
    first started with. If `vendor/` is deleted and bootstrapped again, run `./scripts/down.sh --volumes` first.
11. **The stack has a one-shot container** (`librechat-user-init`), which exits when done. `up.sh` therefore
    starts the stack without `--wait` and polls Langfuse and LibreChat over HTTP. Whether `--wait` would in fact
    fail on it was not tried.

### Image digests pulled

| Image | Digest pulled 3 December |
| --- | --- |
| `cgr.dev/chainguard/minio` | `sha256:33c0bd052ced5ed23feb802e08c43dc241129ceeccec4182be87fdfb7cccfcf7` |
| `clickhouse/clickhouse-server:26.3.62.3` | `sha256:de3e47c64078aa196dae2349e048fc98ba81947f651f5c20e06e46baea8ae40a` |
| `docker.langfuse.com/langfuse/langfuse-worker:4` | `sha256:2d591b0cc903e80f2f874f416d2b4e4829759f0dbfcd5a41a8af14f03f9eb029` |
| `docker.langfuse.com/langfuse/langfuse:4` | `sha256:2618328d9196736b8e368e9725331e26266b0c3b9582d8955b50ee6aaa5ca5a1` |
| `docker:27-cli` | `sha256:851f91d241214e7c6db86513b270d58776379aacc5eb9c4a87e5b47115e3065c` |
| `getmeili/meilisearch:v1.12.3` | `sha256:4acfcbbb9e089aa1aac838cfda3fba7f07aaaef044c23da8acbe0ab741400dac` |
| `ghcr.io/clickhouse/librechat-admin-panel:latest` | `sha256:a395465d1daa3c11495810a8c224df86675985d50de42e98e36eeedbd8aecb94` |
| `ghcr.io/danny-avila/librechat-rag-api-dev-lite:latest` | `sha256:31944d50e1e4dc5ad8ff38efcfadc022bac8e3dbd108c802db646a534f5236e9` |
| `ghcr.io/danny-avila/librechat:latest` | `sha256:c5db3331b845e1f289f8d04c0c77936c4bbe372f76730a804abc1c37e44d23a9` |
| `mcp/clickhouse` | `sha256:51bcd33e17adede7cf6de666a50e9b1275d53fbe0f4ad0cfd7bd35678a5b8c3f` |
| `mongo:8.0.17` | `sha256:9814652e33f0cf8b9fddea8b46dfc9d8e19b130dcfdd7b510ca58bb0d40c8b71` |
| `pgvector/pgvector:0.8.0-pg15-trixie` | `sha256:8809cfffff0082cf260c9ac752f1dd1afc77f6f0a55c4e6411321e78efc3d9a5` |
| `postgres:17` | `sha256:97fb53376be3e4fb1a8a61421daa69dcc3bf2fa39bda3259f5245f9a455af1a9` |
| `redis:7` | `sha256:6b645a37f49b0546582468706b32e71a8b7fbb5ba4583d0f9e27a8004716b738` |

The two forecast images are built locally from the pinned commit. Timestral weights are pinned by the forecast
repo to Hugging Face revision `9874d252ab0aae16f7f7c999f98f98d6ad7d8365`.

## Test data pull (Thursday 3 December 2026)

Done ahead of M1 because the source keeps only 31 days. Nothing is loaded into ClickHouse yet.

### Timings

| What | Time | Notes |
| --- | --- | --- |
| `scripts/pull_pegel.py`, four gauges | 4 s | 12 requests, 1.8 MB, home fibre |
| One series, 31 days of 15-minute readings | about 0.3 s | 3,066 rows, 225 kB of JSON |

### Surprises

1. **The endpoint in HANDOFF section 7 works as written.** No key, no rate limit met. Stations can be addressed
   by name (`KAUB`) or by id; the script uses ids.
2. **The API keeps 31 days, counted from midnight, not 30.** At 22:30 on 3 December the earliest reading was
   2 November 00:15. `start=P30D` leaves the first 46.5 hours behind. A longer window (`P35D`, `P60D`) returns
   everything there is, so the script asks for `P35D`.
3. **15-minute readings from 16 October to 1 November are no longer in the API.** Daily pulls do not bring them
   back. From here on, one pull within any 31 days keeps the series continuous; pull again on Saturday morning for
   fresh readings.
4. **The long history looks finer than HANDOFF feared.** Each station page offers water level and discharge
   "since 01.01.2000", and the help page's sample has 15-minute rows. Formats are JSON, CSV and ZRXP, up to ten
   gauges per ZIP. It is a web form that requires ticking the terms of use, not an API. Downloaded later the
   same evening: see M1, where the 15-minute resolution is confirmed.
5. **All four gauges carry discharge as well as water level**, both every 15 minutes. Discharge runs one reading
   behind (last 22:15 against 22:30).
6. **One gap in 24,523 readings.** Worms water level has no reading for 3 November 14:45. Every other series is
   complete, sorted, and free of duplicates and nulls. The loader still has to cope with gaps.
7. **Timestamps are German legal time with an explicit offset** (`+01:00` now, `+02:00` in summer). The 31 days
   pulled contain no clock change; the long history does.
8. **Licence:** Datenlizenz Deutschland Zero 2.0. See the README.
9. **Everything pulled is inside the held-back period.** HANDOFF M5 says to develop on data up to 15 October
   only, and the API reaches back only to 2 November. M1's forecast of a real series therefore needs the long
   history, or it runs on held-back readings.

## M1. Forecast from SQL (Thursday 3 December 2026)

Done-test met: `sql/forecast.sql` returns a quantile forecast for Kaub water level in one query.

### Timings

| What | Time | Notes |
| --- | --- | --- |
| Forecast stack, first start | 76 s | from M0; builds two images and downloads the weights |
| Upstream example `forecast.sql` | 1.3 s | through `docker compose exec`; first call after an idle hour |
| Upstream examples `anomalies.sql`, `multivariate.sql` | 0.8 s, 0.6 s | |
| Upstream HTTP smoke, SQL smoke, helper checks | 1.1 s, 1.6 s, 0.4 s | all pass; the SQL smoke prints its six zeroes |
| `pull_pegel_history.py`, eight series since 2000 | 35 s | 413 MB of JSON, 944,055 rows per series |
| `load_series.py`, one series | 3.5 s | 939,352 rows up to 15 October |
| `load_series.py`, all eight | 28 s | 7.5 million rows, 40 MiB in ClickHouse |

Time per forecast, in seconds: one SQL request to port 8125 that fetches the history and calls Timestral-209M
once, on CPU. Kaub water level as of 8 October 2026 05:00 local, five runs per cell, each with a different
history (`scripts/time_forecast.py`).

| Context (readings) | Horizon 24 | Horizon 96 |
| --- | --- | --- |
| 512 | 0.19 (0.16 to 0.40) | 0.17 (0.17 to 0.21) |
| 4,096 | 0.45 (0.42 to 0.47) | 0.50 (0.44 to 0.55) |
| 8,192 | 0.68 (0.64 to 0.81) | 0.85 (0.70 to 1.08) |
| 16,384 | refused | refused |

Median, with minimum and maximum in brackets.

### Surprises

1. **16,384 readings cannot be timed.** The model service refuses more than 8,192 readings of history and more
   than 256 steps ahead. Both are constants in `vendor/clickhouse-timeseries-ai/server/engine.py` (`MAX_POINTS`,
   `MAX_HORIZON`), not settings. The refusal takes 0.05 s and its message is vague ("targets channels must be
   nonempty bounded arrays"). Raising it means running a patched copy of the server. Not done.
2. **At 15-minute steps the limits are 85 days of history and 64 hours ahead.** A "wait N days" decision beyond
   two and a half days needs coarser steps. Hourly means would give 341 days of history and 10 days ahead.
3. **Forecasts are fast.** Under a second at the largest context. A backtest of thousands of forecasts costs
   minutes; the agent calls, not the model, will set its budget.
4. **The long history is 15-minute data**, not daily as HANDOFF feared: every series runs from 1 January 2000
   01:00 to today with no missing step and no null. The download is a plain form post with no token; the
   terms-of-use tick is checked only in the browser.
5. **The history and the API disagree for some gauges.** Over the 31 days both cover, Kaub is identical in both
   series. Maxau water level differs by 1 or 2 cm in 1,336 of 3,066 readings (the API mostly 1 cm higher), Mainz
   water level in 35 readings in one night (9 to 10 November), and three other series in one reading each. The
   history also has the Worms reading the API lacks. Use one source per series; do not splice.
6. **Gauge readings can be negative.** Kaub read −6 cm on 1 October 2026, the lowest in the 27 years on file;
   Worms has gone to −33 cm. Nothing may assume a positive level.
7. **`scripts/lib.sh` works only when sourced from bash.** It finds the repo through `BASH_SOURCE`, which zsh
   leaves empty. The scripts themselves run under bash; sourcing the file in an interactive zsh points at the
   wrong folder.

### Not run

- The forecast repo's unit tests (`tests/run.py`). They need its Python dependencies, PyTorch included,
  installed on the host. The smoke tests against the running stack were run instead.
- No forecast was compared with what happened. The query above forecasts 8 to 9 October, inside the
  development period, so that comparison is allowed whenever it is wanted.

## M2. Mistral Large 4 decides (Thursday 3 December 2026)

Done-test met: `uv run python -m hack.agent` returns a valid proposal for a forecast of Kaub water level.
The "Alex decides" on the backtest's call budget is not triggered: the median model call is 2 to 6 seconds,
not over 30.

### Timings

One agent run is two model calls with a forecast between them: the model asks for the forecast, then submits a
proposal. Five runs per reasoning effort, each for a different morning (4 to 8 October 2026, 05:00 local), all
15 valid at the first submission. Seconds; median with the maximum in brackets.

| Reasoning effort | Whole run | First call (asks for forecast) | Second call (proposal) | Tokens per run, in / out |
| --- | --- | --- | --- | --- |
| high (the model's default) | 19.3 (32.0) | 2.5 | 13.0 (29.2) | 2,193 / 2,012 |
| medium | 6.9 (8.7) | 1.6 | 4.7 (6.7) | 2,058 / 830 |
| low | 4.2 (6.9) | 1.0 | 2.2 (4.2) | 1,962 / 522 |

The forecast inside each run (4,096 readings of history, usually 48 hours ahead) took about 0.6 s.

Arithmetic for the backtest, one run after another: 500 agent decisions take about 35 minutes and 1.2 million
tokens at low effort, about 2 hours 40 minutes and 2.1 million tokens at high.

Spent this evening: 77 model calls, about 89,000 input and 38,000 output tokens. The price per token was not
looked up.

### Surprises

1. **The model ID holds.** The API lists `mistral-large-4` with aliases `mistral-large-4-0` and
   `mistral-large-latest`, a context of 1,048,576 tokens, tools and reasoning. So `-latest` does point at Large 4
   today. The code still pins `mistral-large-4`.
2. **The SDK is at 3.11 and its import changed.** `from mistralai.client import Mistral`, not
   `from mistralai import Mistral` as older pages show. Mistral's reasoning page says reasoning needs version 2
   or later.
3. **`reasoning_effort` exists and is the lever.** Large 4 accepts `low`, `medium` and `high`, and uses `high`
   when none is sent (Mistral's reasoning page). Low cuts a run from 19 s to 4 s and the output tokens to a
   quarter. In the second round all three efforts proposed the same action on each of the five mornings.
4. **No 218-second call.** The longest of 77 calls was 29.2 s, at high effort; the longest at low was 4.2 s.
5. **The same input does not always get the same answer.** For 4 October, the first round gave `load_today` at
   high and medium effort and `wait_1_day` at low; the second round gave `wait_1_day` at all three. The backtest
   must cache responses, and one run is one sample. Temperature and `random_seed` were not tried.
6. **The proposal check earned its place.** In the first round, 9 of 15 runs had their first proposal rejected
   and resubmitted, each costing a third call. The one rejection inspected had cited the last reading as a
   "median" forecast figure. Giving the schema an `observed` label for the last reading took rejections to
   0 of 15 in the second round, which is the one in the table.
7. **The SDK does not retry unless told to**, so one call is one HTTP request. The timeout is per call
   (`timeout_ms`), set to 120 s. A timeout or refusal fails the run with the error in the result.
8. **`tool_choice="any"` with `parallel_tool_calls=False`** makes every turn exactly one tool call, which keeps
   the loop to a few lines. The loop stops after six model calls.

## M3. MCP server with an approval gate (Friday 4 December 2026, 00:20)

Done-test met: `uv run pytest` proves that a proposal cannot be executed without a recorded human decision.

### Timings

| What | Time | Notes |
| --- | --- | --- |
| `uv run pytest`, 14 tests | 3.6 s | against the real ClickHouse, scratch database `hack_test` |
| `get_forecast` through the MCP server | 0.5 s | real client over streamable HTTP; 48 hours ahead, stored |
| One agent run at low effort, proposal stored as pending | 5.3 s | two model calls, 1.3 s and 3.4 s |

Checked by hand through a real MCP client: the server lists exactly three tools; a proposal lands as `pending`;
one citing an invented figure is refused and not stored; calling `approve_proposal` returns "Unknown tool";
`hack.decide ... approve` without a terminal exits with an error and the proposal stays pending.

### Surprises

1. **The MCP Python SDK is at 2.3 and `FastMCP` is gone.** It is `from mcp.server.mcpserver import MCPServer`,
   and host and port go to `run("streamable-http", host=..., port=...)`. The client is `from mcp import Client`
   with a URL. Most examples on the web are for version 1.
2. **The SDK's default port is 8000**, which the Agentic Data Stack's own MCP server holds. Ours uses 8765.
3. **A tool that returns a `dict` arrives as JSON text** in `content[0].text`; `structured_content` is empty.
4. **A tool's description is read when it is registered.** Appending the catalogue to the docstring afterwards
   did nothing; it has to go in through `description=`.
5. **In ClickHouse an alias hides the column of the same name.** `SELECT toString(ts) AS ts ... WHERE ts <= ...`
   compared a string with a time and failed. It broke `get_forecast` until a real client called it; a test on the
   real series now covers it.
6. **`argMax` over no rows returns the first enum value, here `approved`.** A gate written as "the latest
   decision is approved" would have opened for a proposal with no decision at all. The gate counts rows instead:
   exactly one approval, no rejection, no earlier execution.
7. **ClickHouse has no transactions and no unique keys.** `decide()` checks and then inserts, so two people
   deciding in the same instant could both get a row in. The gate then stays shut (there is a test for
   conflicting rows). Good enough for one laptop; say so if asked.
8. **Status is derived, not stored.** HANDOFF says `propose_action` "writes a row with status pending". Here the
   row has no status column: tables are append-only, and pending means no decision row exists yet.
   `get_proposal` still answers `pending`.
9. **The terminal check is not authentication.** It keeps a script or a model's tool call from deciding by
   accident. Anyone with a shell here can decide, under any name.
10. **Forecasts shown to a model are stored**, and a proposal points at one. That is how a figure is checked
    against what the model was shown without keeping state in the server, and it leaves an audit record.

## M4. Langfuse tracing (Friday 4 December 2026, 01:00)

Local Langfuse 4.93 from the Agentic Data Stack, Python SDK `langfuse` 5.3. Checked by reading the traces back
through Langfuse's public API, not in the UI.

### Timings

| What | Time |
| --- | --- |
| Agent run at low effort, traced (two runs) | 5.9 s and 5.7 s |
| The same before tracing (M3) | 5.3 s |
| Timestral span inside `get_forecast` (horizon 240 and 256, context 4,096) | 0.44 s and 0.62 s |
| Recording a decision as a score, flush included | 0.09 s |
| Adding a score afterwards, flush included | 0.01 s |
| Trace readable through the API after the run | under 8 s |
| Scores readable through the API | between 8 and 20 s |
| Langfuse unreachable: a traced tool call | 0.12 s, unaffected |
| Langfuse unreachable: a flush | 3.4 s, then the data is dropped with a log line |
| `uv run pytest`, 14 tests, tracing off | 4.0 s |

Two runs cannot show what tracing costs; the difference from M3 is within the spread of the Mistral calls.
4 calls to Mistral Large 4 in this milestone, about 4,300 input and 1,000 output tokens.

One trace of an agent run holds six observations: the run (`agent-run`, type agent), two `mistral-chat`
generations with model, reasoning effort and token counts, the `get_forecast` and `propose_action` tool calls,
and inside `get_forecast` a `timestral-forecast` span with series, as-of time, horizon, context, model name and a
summary of the result.

### Surprises

1. **This Langfuse runs in "v4 events-only mode".** `GET /api/public/traces` and `/api/public/observations`
   answer 404. Reading works through `/api/public/v2/observations?traceId=...` and `/api/public/v3/scores`.
   Most examples on the web use the old endpoints.
2. **The SDK is at 5.3 and the calls have changed.** There is no `start_as_current_span` and no
   `update_current_trace`. It is `start_as_current_observation(name=..., as_type="agent" | "generation" | "tool" |
   "span")`, and the trace's name and tags are set with `propagate_attributes(trace_name=..., tags=[...])`
   wrapped around the first observation.
3. **Anything added to a finished trace becomes a second root.** `create_event(trace_context={"trace_id": ...})`
   marks the new event as a root of the trace, even with a parent span id, and that event carries its own trace
   name (`human-decision`) and no tags. The trace then has two roots that disagree about its name. So the human
   decision is a **score** (`human_decision`, categorical, with who, when and the dry-run message in the
   comment), not a node in the tree. A score leaves the trace as it was.
4. **A time without a zone is shown as local time.** The SDK wrote our UTC `asof` as `03:00:00+01:00`. Tool inputs
   now carry times as text. The first M4 trace (`1c5c16a2...`, proposal `p-3e955cd9`) still shows the wrong offset.
5. **The MCP SDK emits OpenTelemetry spans of its own**, and Langfuse collects them once its client exists. A
   tool call through our MCP server shows as two nested `get_forecast` nodes: the MCP SDK's (no input or output)
   and ours beneath it. The server now starts the Langfuse client at start-up so every call looks the same.
6. **Through MCP each tool call is its own trace.** Nothing ties `get_forecast` and `propose_action` of one
   conversation together; the proposal row keeps the trace of its `propose_action` call. One trace per run exists
   only for `hack/agent.py`. Joining LibreChat's own traces to ours is M6 work.
7. **The model service does not say which model it runs.** The span's model name comes from `TIMESERIES_MODEL`,
   default `timestral-209m`, the same default `scripts/lib.sh` starts the service with.
8. **An empty value in `.env` would hide a key exported in the shell** under `uv run --env-file`. So
   `hack/__init__.py` reads `.env` itself, skips empty values and never overrides a variable that is already set.
9. **`sql/proposals.sql` is split on semicolons.** A semicolon inside a SQL comment broke table creation; the
   tests caught it.
10. **Langfuse has no price for `mistral-large-4`**, so traces show token counts and no cost.

### Not verified

- **The Langfuse UI.** Nobody has looked at these traces in the browser yet, and a person's decision has not been
  recorded on a real proposal: that needs Alex at a terminal. `record_decision` was exercised on a throwaway
  trace with a made-up decision.
- What the UI shows as a trace's duration once a score is added later.
- Langfuse Cloud. The switch is three variables in `.env`; it has not been tried.

## M5, first part. Pre-registration draft and the forecast layer (Friday 4 December 2026, 11:15 to 12:00)

Not the done-test yet. `PREREG.md` is a draft, the forecast layer of the backtest runs on the development period,
and **nothing has run on the held-back period**. The policy layer is not built: it needs the surcharge bands.

### Timings

| What | Time | Notes |
| --- | --- | --- |
| `hack.backtest`, development year, first time | 14 min 23 s | 1,400 forecasts made, 49 already cached; 0.62 s each |
| The same again, from the cache | 3.5 s | no model call; the bootstrap is inside this |
| `hack.backtest --days 14`, first time | 26 s | 49 forecasts, 0.53 s each |
| One hundred forecasts while other commands ran on the laptop | 144 s | against about 55 s otherwise |
| Held-back run, expected | about 2 min | 185 forecasts; not run |
| `uv run pytest`, 21 tests | 4.9 s | 7 new ones; they call no model |
| Cache on disk | 44 MB | 1,449 forecasts of 256 steps, 30 kB each |

No call to Mistral in this part.

### Result on the development period

16 October 2025 to 13 October 2026, 1,449 cut-off times (05:00, 11:00, 17:00, 23:00 local). A check of the
harness, **not evidence**: Timestral may have been trained on these readings. Mean absolute error in cm; the
difference is Timestral minus persistence, with its 90% interval.

| Horizon | Persistence | Drift | Timestral | Difference | Inside 80% | Inside 98% |
| --- | --- | --- | --- | --- | --- | --- |
| 6 h | 2.76 | 2.33 | 1.82 | −0.94 (−1.26 to −0.65) | 78% | 99% |
| 12 h | 4.98 | 4.27 | 3.50 | −1.48 (−2.07 to −0.95) | 79% | 98% |
| 24 h | 8.77 | 7.76 | 6.29 | −2.48 (−3.45 to −1.64) | 84% | 99% |
| 36 h | 12.46 | 12.13 | 9.62 | −2.84 (−4.00 to −1.81) | 85% | 99% |
| 48 h | 15.86 | 17.01 | 13.11 | −2.75 (−4.15 to −1.48) | 83% | 99% |
| 60 h | 18.92 | 22.00 | 16.49 | −2.43 (−4.16 to −0.81) | 81% | 98% |

Timestral's median beats both baselines at every horizon by the rule in `PREREG.md`.

History length, on the 363 cut-off times at 05:00 of the same year. Mean absolute error of Timestral's median in
cm, and seconds per forecast:

| History (readings) | 24 h | 48 h | Inside 80% at 48 h | Seconds per forecast |
| --- | --- | --- | --- | --- |
| 512 (5 days) | 6.62 | 13.49 | 74% | 0.21 |
| 4,096 (43 days), the setting in use | 6.12 | 12.82 | 84% | 0.6 |
| 8,192 (85 days), the service's limit | 5.85 | 12.28 | 87% | 0.85 |

Persistence on the same cut-off times: 8.65 cm at 24 hours and 15.65 cm at 48. By the same bootstrap, 8,192
readings are better than 4,096 at 24 hours (−0.27 cm, interval −0.49 to −0.07) and not clearly at 48 hours
(−0.55 cm, −1.14 to +0.03). 4,096 stays unless Alex changes it before `PREREG.md` is in force.

### Surprises

1. **The year hides months where Timestral does not win.** By month, at 24 hours ahead, its error is far below
   persistence when the river moves (February 2026: 13.1 cm against 21.2; March: 4.2 against 8.4) and level
   with it or slightly worse when the river is calm (April: 4.4 against 4.3; August: 5.6 against 5.4). On the
   last 13 days of the development period (1 to 13 October, 49 cut-off times) it **loses** at 24, 36, 48 and
   60 hours: 4.9 cm against 4.1 at 24 hours. The held-back period can go either way. That is why the rule for
   "beats" was written down first.
2. **The held-back period starts at extreme low water.** The mean Kaub level over 1 to 13 October 2026 was 6 cm,
   after 23 cm in September and 33 cm in August.
3. **The intervals are about as wide as they claim** over the year: the 80% interval held the outcome 78% to 85%
   of the time, the 98% interval 98% to 99%. By month the 80% interval at 48 hours ranges from 63% (February) to
   98% (March).
4. **There is no daily cycle**, so no seasonal naive baseline. Over two development years the mean level by hour
   of day stays within 0.2 cm of the day's mean, and "same time yesterday" is never better than persistence.
   The second baseline is drift (the last 24 hours' change, continued). It beats persistence up to 36 hours and
   loses beyond.
5. **A forecast does not depend on the horizon asked for, and is the same when asked twice.** 256, 192 and 96
   steps from the same cut-off time agree to the last digit. So one stored 256-step forecast serves every
   horizon, and the backtest scores exactly the numbers the agent is shown.
6. **A baseline's pinball loss carries no new information.** Scored at the levels 0.1, 0.5 and 0.9, a single
   number's pinball loss is exactly half its absolute error.
7. **The model service is slowed by anything else on the laptop.** It uses about two cores. Do not run other
   work during a timed backtest.
8. **Cut-off times follow the local clock**, so they shift in UTC when the clocks change on 25 October 2026:
   05:00 local is 03:00 UTC before and 04:00 UTC after. A test covers it.
9. **A trace with 1,401 observations is stored without trouble.** The root holds the whole table. Langfuse's
   read API returns 100 observations per page.
10. **The forecast span moved** from `hack/tools.py` into `hack/forecast.py`, so every forecast is traced the same
    way whether the agent or the backtest asks for it.
11. **More history helps a little, and too little hurts.** See the table above. Five days of history widen
    the error by about half a centimetre at 24 hours and make the 80% interval too narrow.

### Not done

- Nothing on the held-back period. `PREREG.md` is a draft with five open items (its section 9).
- Layer 2: the default policy, the agent and perfect hindsight.
- The block length of the bootstrap (5 days) is a judgement, not something tuned or tested.
- The backtest traces have not been looked at in the Langfuse UI.

## M5, second part. The policy layer (Friday 4 December 2026, 11:50 to 12:10)

Not the done-test yet. The policy layer runs on the development period with a proposed band table.
**Nothing has run on the held-back period.** `PREREG.md` stays a draft until Alex confirms the table.

### Timings

| What | Time | Notes |
| --- | --- | --- |
| Agent run at low effort with the cost table in its task text | 12.6 s median, 32.9 s longest | 29 runs; it was 4 to 6 s without the table |
| One Mistral call in those runs | 5.9 s median, 27.4 s longest | two calls per run, none rejected |
| Tokens per run, in / out | 2,767 / 934 | 1,962 / 522 without the table |
| `hack.backtest --days 30 --until 2026-08-15 --agent`, first time | 7 min 9 s | 29 agent runs, forecasts from the cache |
| The same again | 1.4 s | no model call |
| Both layers for the development year, without the agent, from the cache | 4.0 s | the forecast layer alone took 3.5 s |
| Held-back run with the agent, expected | about 12 min | 185 forecasts, 47 agent runs, about 94 calls |
| `uv run pytest`, 29 tests | 4.7 s | 8 new ones |

58 calls to Mistral Large 4 in this part: 80,267 input and 27,102 output tokens.

### Result on the development period

A check of the harness, **not evidence**. Costs in euros per 40' container under the proposed table.

| Window | Decision times | Default | Agent | Hindsight | Achievable gain | Captured by the agent |
| --- | --- | --- | --- | --- | --- | --- |
| 16 October 2025 to 13 October 2026 | 363 | 117,308 | not run | 110,663 | 6,645, on 59 days | not run |
| 16 July to 13 August 2026 | 29 | 30,215 | 29,505 | 28,900 | 1,315, on 7 days | 710, which is 54% |

In the 29-day window the agent chose to wait 4 times. Three of those saved money and one cost the same. It had
no false alarm and no run without a valid proposal. It missed 4 of the 7 days on which waiting would have paid.

### Surprises

1. **Waiting rarely pays.** Over the development year, perfect hindsight beats "load today" on 59 of 363
   mornings and by 5.7% of the total cost. Most of that is in July and August 2026, when the level crossed
   several bands. A flat or falling river leaves nothing to gain: 1 to 13 October 2026 has no gain at all,
   because every reading was below 25 cm, in the dearest band.
2. **So the held-back result may be a small number on few days.** If the level sat in one band for most of the
   47 days, the share captured rests on a handful of decisions, or is undefined. `PREREG.md` says what the table
   prints in that case.
3. **The cost table makes the agent slower.** A run went from about 5 s to 12.6 s at low effort, and output
   tokens from 522 to 934 a run. Still far from the 30 s that would need Alex's decision under M2.
4. **The carrier's pages refuse automated fetching** (HTTP 403). The table was read in Chrome instead. The
   published tables fold away behind checkboxes, so the page's plain text does not contain them.
5. **The carrier changed its table during 2026.** The notice of 16 July stops at 41 cm. The notice of
   25 September adds bands down to below 25 cm, raises three middle bands and applies from 1 November. The
   backtest uses the later table for the whole window; `PREREG.md` says so.
6. **The notice's last line is ambiguous**: "30cm - 25cm" and then "From 25cm". It is read here as 25 cm and
   above, and below 25 cm. It also says transport "cannot be guaranteed" at or below 80 cm at Kaub, which the
   cost model ignores.
7. **A day later is not always 24 hours later.** The loading day's level is read at 05:00 local time, which is
   25 hours after the previous day's on 25 October 2026. `policies.days_later` works on the local clock.
8. **A failed API call must not become an answer.** The agent's result now says whether a call to Mistral
   failed. The backtest stops on that and keeps nothing, so the run can be made again; a model that produces
   no valid proposal is kept and scored as the default.
9. **The backtest's proposals would have flooded the approval list.** They go to their own database,
   `hack_backtest`. `clickhouse.DB` is switched for the duration and switched back.

### Not done

- Nothing on the held-back period.
- Alex has not confirmed the band table or the choice of the 40' column.
- The agent was tried on one 29-day development window, once. How much its answers vary between runs was not
  measured here.

## M5, third part. The held-back run (Friday 4 December 2026, 12:40 to 12:56)

Done-test met: `uv run python -m hack.backtest --held-back` prints one table with the baselines, Timestral and
the three policies. It ran once, under `PREREG.md` as committed in `10d4d47`. The printed result is in
`docs/backtest-held-back.txt`.

### Timings

| What | Time | Notes |
| --- | --- | --- |
| `load_series.py --held-back KAUB_W` | not timed | 944,055 rows (a plain load of one series took 3.5 s); the other seven series still end on 15 October |
| The whole held-back run | 11 min 50 s | 12:39:43 to 12:51:33 |
| 185 forecasts | 97 s | 0.52 s each |
| 47 agent runs | 610 s | 12.3 s median, 24.1 s longest |
| One Mistral call in those runs | 5.4 s median, 16.9 s longest | 95 calls: one run had a proposal rejected and sent it again |
| The table again, from the cache | 2.0 s | no model call; identical output |

95 calls to Mistral Large 4: 134,360 input and 45,487 output tokens.

### Result, layer 1: the forecast

16 October to 1 December 2026, 185 cut-off times. Mean absolute error in cm; the difference is Timestral minus
persistence, with its 90% interval.

| Horizon | Persistence | Drift | Timestral | Difference | Verdict | Inside 80% | Inside 98% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 6 h | 3.30 | 2.56 | 2.00 | −1.30 (−1.93 to −0.74) | beats | 77% | 98% |
| 12 h | 6.11 | 5.06 | 4.07 | −2.04 (−3.27 to −0.96) | beats | 78% | 97% |
| **24 h** | 11.02 | 10.09 | 8.46 | −2.56 (−4.64 to −0.71) | **beats** | 76% | 97% |
| 36 h | 15.57 | 15.55 | 13.01 | −2.56 (−5.77 to −0.17) | beats | 68% | 95% |
| **48 h** | 19.84 | 20.61 | 17.16 | −2.69 (−6.80 to +0.56) | **no clear difference** | 65% | 94% |
| 60 h | 24.09 | 25.31 | 21.04 | −3.05 (−7.63 to +0.81) | no clear difference | 65% | 91% |

- **At 24 hours Timestral beats "tomorrow equals today".** Its error is 8.5 cm against 11.0 cm.
- **At 48 hours Timestral does not beat "tomorrow equals today"** by the rule written down beforehand. Its error
  is lower, 17.2 cm against 19.8 cm, but the interval on the difference includes zero.
- Against drift it beats at 6, 12 and 24 hours and shows no clear difference from 36 hours on.
- **Its intervals are too narrow beyond a day.** The 80% interval held the outcome 65% of the time at 48 and
  60 hours, and the 98% interval 91% to 94%. On the development year both were close to what they claim.
- Pinball loss is lower than persistence's at every horizon (2.87 against 5.51 at 24 hours, 6.00 against 9.92
  at 48). No interval was pre-registered for it.

### Result, layer 2: the decision

47 decision times at 05:00, costs in euros per 40' container.

| Policy | Total cost |
| --- | --- |
| Default (load today) | 37,290 |
| Agent (Mistral Large 4, low effort) | 37,095 |
| Perfect hindsight | 32,580 |

- Achievable gain: 4,710, on 14 of the 47 mornings.
- **The agent captured 195 of it, which is 4%.**
- It chose to wait 6 times. Two of those saved money (70 and 125) and four cost the same. No false alarm, and
  no run without a valid proposal.
- It loaded on 12 of the 14 mornings on which waiting would have paid.

### Why the agent captured so little (looked at afterwards, not pre-registered)

- **The forecast did not see the rises.** All but 140 of the 4,710 was in two rises of the river, 24 to
  25 October and 10 to 20 November. On 11 November the level was 17 cm and the 48-hour forecast had a
  median of 18.5 cm and a 90% quantile of 34 cm; the reading was 63 cm. On 17 November: median 54 cm,
  90% quantile 74 cm, reading 113 cm.
  A model that sees only the Kaub series cannot know that rain has fallen upstream.
- **The agent followed the median.** Its reasons on those mornings say that the median stays in the same band or
  a dearer one, so waiting offers no expected saving. That is consistent with what it was shown.
- **It did not use the fact that waiting was free.** Below 25 cm the surcharge cannot get worse, so waiting
  could not lose, and the upper quantiles reached a cheaper band on some of those mornings. It still proposed
  loading.

These three points are leads for Saturday (upstream gauges as covariates, a task text that weighs the quantiles
against the costs). They may be developed on readings up to 15 October only. The held-back period is used up
for this series: anything tuned after looking at this result is no longer tested on unseen data.

### Surprises

1. **The run went through at the first attempt.** No failed call, no dropped comparison, 185 cut-off times and
   47 decision times as `PREREG.md` said.
2. **The forecast result is mixed, not bad.** Timestral's error is lower than persistence's at every horizon,
   by 2.6 to 3.1 cm from 24 hours on, but 47 days are too few to call the difference at 48 and 60 hours.
3. **Coverage beyond a day is lower than the development year's average.** 83% inside the 80% interval at
   48 hours there, 65% here. Single months of the development year went as low as 63%, so this is inside what
   was already seen: the window held two fast rises.
4. **Waiting paid more often here than in the development year**: on 14 of 47 mornings against 59 of 363, and
   the achievable gain was 12.6% of the default cost against 5.7%.
5. **The MCP server's "now" has moved.** `hack/server.py` forecasts from the last reading in the database, which
   for Kaub is now 3 December 22:30 local. A plain `load_series.py` would move it back to 15 October.

### Not done

- The backtest traces have not been looked at in the Langfuse UI. Through the API: 47 `agent-run` traces carry
  the tags `backtest` and `held-back`, and the forecast run is trace `97b82b03...`.
- One sample of the agent per morning. How much the 4% would move with another sample is not known.
- No second series, so no second held-back test is available without new data.

## M6. Chat surface (Friday 4 December 2026, 14:05 to 14:55)

Done-test met at 14:43: Alex sent one chat message in LibreChat. Mistral Large 4 called our MCP tools, the
proposal was stored as pending, and LibreChat's own trace reached the same Langfuse project as ours.

**Alex decided (4 December, 14:47): LibreChat is the demo surface.** Later the same afternoon: a console for the
approvals is wanted as well, as event work. Nothing of it was built before the event.

### Timings

| What | Time | Notes |
| --- | --- | --- |
| Recreate the LibreChat container with the new config | 19 s | until healthy; no other container was touched |
| LibreChat initialises our MCP server | 141 ms | at start-up; three tools found |
| MCP `initialize` from inside the container | under 1 s | through `host.docker.internal` to a server listening on loopback |

### The chat test

"Get the forecast for KAUB_W for the next 48 hours and propose one action." Proposal `p-55de096f`: `load_today`,
pending, `proposed_by = mcp`.

| What | Time | Notes |
| --- | --- | --- |
| The whole answer | 31.9 s | three calls to Mistral Large 4 |
| Call 1: decide to fetch the forecast | 2.1 s | 658 tokens in, 28 out |
| `get_forecast` through MCP | 0.7 s | as seen by LibreChat |
| Call 2: write the proposal | 22.7 s | 1,320 in, 1,534 out: it copied all 41 figures into the proposal |
| `propose_action` through MCP | 0.04 s | |
| Call 3: the summary shown | 6.3 s | 2,889 in, 559 out |

In all 4,867 input and 2,121 output tokens, plus 909 reasoning tokens. LibreChat sent no reasoning effort, so the
model used its default.

Traces in Langfuse for this one message: LibreChat's `AgentRun` (tags `librechat`, `agent`; user and session
set; 24 steps, three of them generations with token counts), and ours, `get_forecast` (with the
`timestral-forecast` span inside) and `propose_action`.

### What was checked before the chat, and how

| Claim | Evidence |
| --- | --- |
| LibreChat reads our config | `CONFIG_PATH=/app/librechat.hack.yaml` in the container; "Custom config file loaded" with the Mistral block in the log |
| The four parameters are dropped | `dropParams` is in the parsed config. Not seen in a real request |
| Our MCP server is registered | Log: `[MCP][hack] Tools: get_forecast, propose_action, get_proposal`, "Server Instructions: configured (143 chars)" |
| The container can reach Mistral with the key | `GET /v1/models/mistral-large-4` from inside the container: HTTP 200, `function_calling: true` |
| LibreChat has the Langfuse settings | The three `LANGFUSE_` variables are set in the container; the public key is the one in our `.env` |
| Nothing is published beyond loopback, `vendor/` is unmodified | `scripts/check.sh` |

### Surprises

1. **The MCP library refuses the container's requests by default.** A server on `127.0.0.1` answers only when the
   `Host` header is a loopback name; anything else gets HTTP 421. The container says
   `Host: host.docker.internal:8765`. `hack/server.py` now allows that one name on its own port, and a test
   checks that another port or another name is still refused.
2. **A container on Docker Desktop reaches a host process that listens on loopback only.** So the MCP server
   did not have to listen on all interfaces. Not tried on OrbStack or Linux.
3. **Compose passes a shell variable through when the override names it without a value.** `stack_compose`
   unsets only the names in the stack's `.env`, and `MISTRAL_API_KEY` is not one of them. The key is in no file.
   It is visible in `docker inspect` of the LibreChat container.
4. **The stack already shows the pattern for a second config file**: its e2e override sets `CONFIG_PATH` to a
   new mount path. Ours does the same, so `vendor/` stays untouched.
5. **LibreChat calls the config version outdated** ("Outdated Config version: 1.3.1"). That is the stack's own
   version line, copied; the stack's file gives the same warning.
6. **Order matters, twice.** LibreChat connects to the MCP server when it starts; started the other way round,
   the sure fix is `docker restart agentic-data-stack-librechat-1` (7 to 19 s). And the MCP server creates its
   tables at start, so it needs the forecast stack's ClickHouse, which has no restart policy and stays down
   after Docker restarts. From cold: `up.sh`, the server, restart LibreChat. Read from the code and the Compose
   files, not tried from cold.

7. **The chat worked at the first message.** Mistral accepted the tool schemas LibreChat builds from our MCP
   server, and LibreChat passed our server's instructions to the model as a system message.
8. **The first word of each piece of text is missing in the chat**: "got the 48-hour forecast", "! Here's a
   summary". It is missing in LibreChat's own trace too. **Cause found, not fixed.** Mistral streams its
   reasoning as list-shaped content and the answer as plain strings. At the change-over one delta holds both:
   the last piece of reasoning and the first piece of the answer (seen directly:
   `[{"type": "thinking", ...}, {"type": "text", "text": "The current"}]`, then `" water level at KA"`).
   LibreChat keeps the strings and drops that piece. Seen in one of three direct calls, the one that followed
   a tool result. **No setting turns the reasoning off**: `reasoning_effort: none` is refused (HTTP 400; only
   low, medium and high exist), and low still reasons. So a reasoning effort in the endpoint config would make
   the chat faster but would not bring the word back. What is left to try: LibreChat's "disable streaming"
   switch in the chat's parameters, or a small pass-through between LibreChat and Mistral that mends that one
   delta. Neither was tried.
9. **The chat is not the backtested agent.** It gets the catalogue (in the tool's description) and the
   server's two sentences, but not the cost table, which is in `hack/agent.py`'s task text. It argued from the
   level alone. To show the measured agent in LibreChat, its task text has to reach the chat, through a saved
   LibreChat agent or the server's instructions. That is the idea's logic, so it waits for Saturday.
10. **LibreChat's trace and ours are separate.** One message gave three traces. Nothing links them but the time
    and the proposal's own trace id.
11. **LibreChat records the model call as `ChatOpenAI`**, with empty model parameters. The dropped parameters
    cannot be seen in the trace; that the call succeeded is the evidence.

12. **The tested chat ran at the model's default reasoning effort, which is high.** `hack/agent.py` uses low.
    At 15:41 the endpoint got `addParams` with `reasoning_effort: low` in `config/librechat.yaml`. LibreChat was
    restarted (healthy after 7 s) and its log shows the setting. **Not tested in a chat yet**, so the 32 s above
    is still the only measured figure.

Calls to Mistral for this milestone: three by the chat, and four small ones of mine to look at the stream (one
of them the refused one). 164 today.

### Not done

- The handoff's open question, whether LibreChat's saved agents can use a custom endpoint, is untested. A plain
  chat with the MCP server ticked does not need a saved agent.
- What LibreChat does when the MCP server restarts under it was not tried.
- Looking at the approved proposal's trace and score in the Langfuse UI.
- Rejecting or approving the four earlier test proposals. They are still pending.

### The approval (15:52)

Alex approved `p-55de096f` in a terminal: `uv run python -m hack.decide p-55de096f approve`. This is the first
decision a person recorded on a real proposal, which M4 had left open, and it closes the loop: chat, forecast,
proposal, pending, approval, dry run, trace.

| What | Time | Notes |
| --- | --- | --- |
| The approve command, as the shell timed it | 0.7 s | prints the proposal, the decision, the dry run and the trace address |
| From the decision row to the dry-run row | 26 ms | 14:52:46.466 to 14:52:46.492 UTC |
| Listing the pending proposals | 1.0 s | |
| Showing one proposal | 0.3 s | |

Read back afterwards: one row in `hack.decisions` (approved, by `alexbeverage`), one row in `hack.action_log`
(`dry_run = 1`), and on trace `bbf9ee0d...` the score `human_decision = approved`, with who, when and the dry-run
message in its comment. The proposal's status is now `executed`.

- **`/api/public/v3/scores` leaves the comment out unless asked**: add `fields=core,details`.
- Showing a proposal prints all 41 figures it cites. On stage that is a page of scrolling.

## Can a team member run it? (Friday 4 December 2026, 16:00 to 16:08)

Checked from a clean clone in a scratch folder, with the stacks left running. Then pushed to a private GitHub
repo.

| What | Time | Notes |
| --- | --- | --- |
| `scripts/bootstrap.sh` in the clone | 3 s | both upstream repos at their pinned commits |
| `uv sync` in the clone | 1 s | packages already in uv's cache on this laptop |
| `uv run pytest` in the clone | 4.9 s | all pass |
| `hack.backtest --held-back --detail` in the clone | 80 s | 185 forecasts made again in 79 s; the agent's answers from git |

- **The clone printed the committed held-back table exactly.** Only the "made in N s" line differs. So the
  forecasts are repeatable and the result does not depend on this checkout.
- **Not repeated: `up.sh` from an empty clone.** That passed on Thursday (M0). Doing it today means tearing down
  the stacks with their data. Today's LibreChat additions were checked on the running stack only.
- **The held-back run takes every reading in the database**, as `PREREG.md` says ("a newer download extends the
  held-back period"). A team member who downloads on Saturday therefore gets more days than Friday's table.
  `--first-run` now stops at the last reading Friday's run had and prints that table again. The default is
  unchanged, and so is `PREREG.md`.
- **The README's start order was wrong from cold** (server, then `up.sh`). Corrected: the server needs the
  forecast stack first.
- No secret is in the git history: searched for the Langfuse keys, a Mistral key and the stack's login password.
- **Pushed to GitHub as a private repo**, `beverage/mistral-hackathon`, with the `pre-event` tag. A clone from
  GitHub passes the 31 tests. Nobody but Alex has access until he invites someone.


## Process plumbing (Friday 4 December 2026, 16:27 to 16:48)

The guard, hooks, pre-commit hook, CI and decisions folder of the last hackathon, ported to this repo. Proved
from a sibling worktree, made from a snapshot of the work before it was committed.

| What | Time | Notes |
| --- | --- | --- |
| The hook, one tool call | 65 to 107 ms | twelve calls; Python starts, three or four `git` calls, two `.env` files read |
| The guard over every tracked file | 0.24 s | 152 files; the same answer from Python 3.9 and 3.15 |
| `uv run pytest`, 42 tests | 4.9 s | 11 of them new |
| The tests against a scratch plain ClickHouse | 4.5 to 4.6 s | 26.3.62.3 and 26.8.54.12: 41 pass, 1 skips (it needs the loaded series) |
| Two test runs at once, primary checkout and worktree | 4.8 s and 5.3 s | both pass, each in a scratch database of its own |
| CI's first run on GitHub, start to end | 50 s | green, at 16:48 on the push; 24 s of it starting the ClickHouse container |
| In that run: the guard, `uv sync --locked`, `uv run pytest` | under 1 s, 1 s, 6 s | 152 files clean; 41 passed and 1 skipped in 4.22 s |

Tried against the real hook, with this repo and a worktree of it: an edit on `main` is refused, and allowed with
`GUARD_ALLOW_MAIN=1`; an edit in a worktree is allowed, also from a session started in the primary checkout; a
second session in that worktree is refused until the first ends; a scratch file outside the repo is allowed;
`.env`, `vendor/` and `PREREG.md` are refused; a key literal, the value of `MISTRAL_API_KEY` and the stack's
login password are refused, each named and none printed. The pre-commit hook refused a commit with a key staged
and let the next one through. From the worktree `up.sh`, `down.sh`, `bootstrap.sh` and `make_env.sh` refused and
the same 15 containers were running afterwards; `check.sh` passed there; the primary checkout's `.env` was read.

- **GitHub refuses the rule for `main` on this repo.** Rulesets and branch protection answer HTTP 403, "Upgrade
  to GitHub Pro or make this repository public". A request to allow auto-merge is accepted and the setting
  stays off. The last hackathon's repo was public. The rule is in the repo as a file, with a test, and is not on.
- **The hooks came alive in the running agent session** as soon as `.claude/settings.json` was written, without
  a restart. The first thing the live hook blocked was the agent's own command, and wrongly: a port, a line
  break written out as backslash-n and an e-mail address further on were read as `user:password@`. The worktree
  proof had just found the same in the guard's own test file. A backslash now ends the candidate.
- **A secret's name is matched by its ending, not anywhere in it.** `NEXTAUTH_URL` contains AUTH and holds
  Langfuse's local address; matched anywhere, every command naming that address would have been blocked.
- **The guard judges the checkout a file is in, not the folder the session started in.** The last hackathon's
  judged the session's folder, so a session on `main` could not write a scratch file outside the repo either.
- **`astral-sh/setup-uv` has no moving major tag.** `@v10` does not exist; the workflow names `v10.4.2`.
  `actions/checkout@v7` exists.
- **`up.sh` from a worktree would have cloned a second `vendor/`, generated new passwords and started the same
  two Compose projects against the old volumes.** Read from the scripts, not tried. The refusal was tried.
- **A killed test run leaves its scratch database behind** (`SHOW DATABASES LIKE 'hack_test_%'`).
- **CI needed no change after its first run.** The plain ClickHouse 26.8 came up healthy, and the one test that
  needs the loaded series skipped, as it had against the scratch containers here.
- **16:58, Alex: until Saturday changes go straight to `main`, with no pull request.** The guard still refuses an
  agent's edits in a checkout on `main`, so this entry was written in a sibling worktree and `main` was
  fast-forwarded to its branch. The agent did not set `GUARD_ALLOW_MAIN` for itself: that is a person's to set.
- Not tried: a pull request, the Codex hooks, the rule for `main`, and any machine but this one.

## Cold start (Friday 4 December 2026, 21:52 to 21:58)

The order the hand-back gives for Saturday morning, run from stopped stacks for the first time. The state of
both stacks was written down before (containers and image ids, row counts, Langfuse, LibreChat) and compared
after. Docker Desktop itself was not restarted, and no call to Mistral was made.

| What | Time | Notes |
| --- | --- | --- |
| `./scripts/down.sh` | 17 s | no container of either project left; 11 volumes kept; every port closed |
| `./scripts/up.sh` | 83 s | forecast stack 54 s, with a 235 MB download; agentic stack 28 s |
| Our MCP server until it answers | 3 s | `uv run python -m hack.server` |
| `docker restart agentic-data-stack-librechat-1` until it answers | 4 s | it listed our three tools 145 ms after connecting |
| `./scripts/check.sh` | 1 s | all nine checks pass |
| From `down.sh` starting to `check.sh` passing | 2 min 22 s | 21:52:26 to 21:54:48 |
| `uv run pytest` afterwards | 5.4 s | 42 pass, the one on the real series and the model service included |
| One forecast, 4,096 readings, 24 steps | 0.49 s | as before |
| The held-back backtest from nothing, in a new worktree | 94 s | 185 forecasts in 91 s; the agent's answers from git |

- **The order works as written.** Started while our server was down, LibreChat logged "Failed to connect after
  3 attempts" for it and offered none of its tools. After our server was up and LibreChat restarted, it logged
  the three tools: `get_forecast`, `propose_action`, `get_proposal`.
- **`up.sh` changed the ClickHouse version, and said nothing.** The script passes `--build` on every start. The
  build asks the registry what `clickhouse/clickhouse-server:26.8` is today; since Thursday's build the tag had
  moved from 26.8.54.12 to 26.8.55.16. BuildKit downloaded 235 MB and rebuilt the image, `apt-get` step included.
  It showed only as a different image id in the before-and-after comparison (`aeca091736e9`, then
  `031f4cdd121a`). The model image and all the stack's images are unchanged.
- **The result is the same on the new version.** The held-back table, made again from an empty forecast cache,
  matches `docs/backtest-held-back.txt` in every figure. Only the "made in" time and the trace id differ.
- **Every count is as before**: 7,519,519 readings in 8 series, 6 forecasts, 5 proposals, 1 decision, 1 dry
  run, 76 backtest proposals; Langfuse answers with the same project keys and still has the day's traces;
  LibreChat has its 1 user, 1 conversation and 2 messages.
- **What this means for Saturday**: each `up.sh` may download and change ClickHouse again, on the venue's
  network. Whether `up.sh` starts at all with the network off is still not tried; the build's first step is a
  look-up at the registry. The earlier image is still on this disk, untagged, should it be wanted back.
- LibreChat's log also says "Stored stub config for recovery via reinitialize" for a server it could not reach,
  so it may be able to reconnect without a restart. Not tried.
- Not covered: a restart of Docker Desktop itself; a chat message after the restart, which needs Alex's login.

## `up.sh` builds only when asked (Saturday 5 December 2026, 00:27 to 00:34)

Alex's word on the cold start's finding: change it. `up.sh` passed `--build` to Compose on every start. Now it
passes it only when `up.sh` itself is given `--build`. Without it, Compose builds an image only when there is
none of that name on the machine.

| What | Time | Notes |
| --- | --- | --- |
| `./scripts/up.sh` on running stacks | 4 s | no build step, no look-up at a registry, no container of the forecast stack touched |
| `./scripts/up.sh --pull` | at once | "usage: up.sh [--build]", exit 2, before anything starts |
| `./scripts/up.sh --build` on running stacks | 5 s | three look-ups at registries, every step cached, both image ids unchanged, no container recreated |
| Forecast stack stopped (`docker compose down`, volumes kept), then `./scripts/up.sh` | 14 s | forecast stack 11 s, against 54 s on Friday; no build step; ClickHouse 26.8.55.16 |
| `uv run pytest` | 6.2 to 6.6 s | 44 pass; the two new ones take 0.9 s |
| `./scripts/check.sh` after each start | 1 s | all nine checks pass |

- **Compose's own choice was read from dry runs first** (`docker compose --dry-run up`). With the images present
  and no `--build`, it builds nothing. With `--build`, it builds both. Under another project name, where no
  image of that name exists, it builds both without being asked: so a fresh clone still builds on its first
  start. That last case was read from the dry run only.
- **`--build` was run for real only after the registry was asked for the tag's digest**
  (`docker buildx imagetools inspect`). It was still `sha256:b183a9a48a57...`, the one Friday's image was built
  from, so the build could only find its cache. Had the tag moved again, the flag would not have been run.
- **The state of both stacks is identical** before the change and after the last start, by the same script as
  for the cold start: image ids, versions, every count.
- One container runs again on every `up.sh`, as it did before the change: the upstream stack's one-shot
  `agentic-data-stack-librechat-user-init-1`.
- `up.sh` prints the ClickHouse version once the forecast stack is up, so a change shows in its output.
- `tests/test_up.py` runs the real `up.sh` beside stand-ins for `lib.sh`, `bootstrap.sh`, `make_env.sh` and
  `curl`, and reads the Compose calls it makes. Both tests fail against the script as it was.
- Not tried: a start with the network off, which is Alex's to run; a first start on a machine without the
  images, with the changed script; the agentic stack was not stopped this time. Our MCP server was left running
  through the forecast stack's restart, and no tool call was sent to it afterwards.

## Saturday morning's start (Saturday 5 December 2026, 08:46 to 08:50)

Alex ran `./scripts/up.sh` in a terminal. Both stacks had stayed up overnight, so nothing had to start.

| What | Time | Notes |
| --- | --- | --- |
| `./scripts/up.sh` on running stacks, from a shell without the key | 15 s | forecast stack 1 s, ClickHouse 26.8.55.16, no build; LibreChat recreated in 12.7 s |
| `./scripts/up.sh` again, with the key | 14 s | LibreChat recreated in 12.3 s |
| `./scripts/check.sh` | 0.8 to 1.6 s | failed after the first start, all nine pass after the second |

- **A start from a shell without `MISTRAL_API_KEY` takes the key away from a LibreChat that has one.** `up.sh`
  printed its note and went on. Compose saw a changed setting and recreated the container with an empty key.
  `check.sh` then failed on "LibreChat has no Mistral key", which is what that check is for. A second `up.sh`
  with the key put it back at 08:47:37. Not changed: `up.sh` could stop when the key is missing, instead of
  noting it. Alex decides.
- **A key typed in front of a command stays in the shell's history.** `read -s MISTRAL_API_KEY`, then
  `export MISTRAL_API_KEY`, puts it in the shell without that.
- **LibreChat found our MCP server by itself this time.** The server was already up when Compose recreated
  LibreChat, so it connected as it started and logged the three tools at 08:47:45. The separate
  `docker restart` in the morning order is needed only when LibreChat started before the server.
- From inside the LibreChat container, Mistral's API and our MCP server both answer (HTTP 401 with no key sent,
  and HTTP 400 to a bare GET). The upstream stack's own `ClickHouse-Cloud` server did not connect at this
  start: it answers HTTP 401, a login we do not have. It is not ours and nothing here uses it.
- 08:49: VassoD invited to the repo with write access, on Alex's word. Pending until she accepts.
- Not done: a chat message since the restarts; it needs Alex's login.

## Teamroom (Saturday 5 December 2026, 09:55 to 10:01)

VassoD's tool (`npm install --global teamroom`, version 0.5.0): each agent session sees which files other
sessions are changing. She pushed its setup to `main` at 09:53 (`07d9349`: `.mcp.json` and a section of
`AGENTS.md`), and Alex joined the room from the primary checkout at 09:55. What follows was read from the
installed code and from what the join left in the repo. Teamroom itself was not run by an agent.

- **It leaves our process alone.** Its Claude hooks go into the git-ignored `.claude/settings.local.json`, not
  into `.claude/settings.json`. It kept `core.hooksPath` and did not touch `pre-commit`. Its hooks fail open,
  with a 5 s network timeout. Its tools post notes and check files, and none touches a proposal. The room's
  token is in `.git/teamroom.json`, readable by its owner only.
- **Joining left an untracked `.mcp.json`** in the primary checkout, identical to the committed one. It blocks
  a pull until it is removed.
- **Its four git hooks land in `.githooks/`**, our tracked hooks folder, as untracked files that carry one
  machine's paths. They are git-ignored now. They exist in the primary checkout only: the hooks path is
  relative, so a worktree looks in its own `.githooks/`, and teamroom's git hooks do not fire there.
- **What leaves the laptop:** file paths, branch names, commit ids, notes and member names, to
  `teamroom.fly.dev`. Never file contents. A note is free text, so the guard now reads teamroom's MCP calls
  too, and refuses a note with a key in it.
- Not tried: teamroom from inside a worktree, where by its code it installs its Claude hooks on first use; an
  overlapping edit being paused; the Codex side.

## The Texas cold-snap test (Saturday 5 December 2026, 11:07 to 11:16)

A first look at the Texas idea on development years, `hack/coldsnap.py`. Its result is in `docs/coldsnap-2011.txt`.

- Downloads: the `ercot` file from Hugging Face, 14.5 MB, and eight temperature files from Open-Meteo, about
  3.5 MB each. Loading them, 18 series and 2.7 million rows: 9 s.
- One forecast with 4,096 hours of history, 168 hours ahead: 0.8 s from the load alone, 1.4 to 1.5 s with a
  temperature series as an input known in advance. 93 forecasts in 94 s.
- **`aiForecastMultivariate` fails on a reading that is not a number**, and says only "time-series UDF failed".
  The ERCOT file has one such reading per zone per year: the hour the clocks skip in March. The loader fills it.
- **`HAVING nan > 0` is always false.** `nan` is a literal in ClickHouse, so a column given that name is not
  what gets compared. The first check for missing readings found none because of it.
- **An alias with a column's name hid the column in WHERE**, as in M3. The weighted temperature came out empty.
- Not run: the eight zones, about 15 minutes. The model service takes one call at a time, so the run would
  hold it for that long.

## The price forecast's error on ClickHouse Cloud (Saturday 5 December 2026, 12:40 to 13:25)

Vertical 1, step 4. The table is in `docs/forecast-prices-dev.txt`: 60 development days, 17 August to
15 October 2026, `PRICE_DE_LU`. Timestral's median beats both baselines (MAE 29.4 EUR/MWh against 43.1 for the
same quarter-hour yesterday and 53.6 for a week before). Its q10-q90 band holds 69% of the prices, not 80%.

| What | Time | Notes |
| --- | --- | --- |
| `scripts/load_prices.py` to Cloud, both zones | 1.5 s each | 36,480 rows each, up to 15 October 21:45 UTC, no gap |
| `price_forecast --load-local`, 337 days of local forecasts | 2 min 53 s | one insert per day over the network |
| `price_forecast --days 60`, every forecast stored | 44 to 53 s | no model call; about 0.8 s a day in round trips to Cloud |

- **The Cloud service has no `aiForecast`.** Only `default`, `system` and `information_schema`, and none of the
  forecast functions. So the forecasts are Sami's, made on this laptop by `scripts/local_timestral.py` (same
  weights, same 4,096 quarter-hours of history, not the same code path) and stored with
  `model = 'timestral-209m-local'`. The table prints the model it read.
- **Port 8443 is blocked on the venue's network**, even to a public test host. Cloud answers on 443:
  `CLICKHOUSE_URL` has no port.
- **`scripts/load_prices.py` sent no credentials**, so it failed on Cloud. It now sends the same two headers as
  `hack/clickhouse.py`.
- The full development year, run at 13:45 (`--days 337`, 3 min 26 s, every forecast stored): MAE 21.2 against
  31.1 and 38.2, both "beats"; q10-q90 holds 77.2%. The last 60 days are the hardest of the year. France is cut.

## The chat in our look (Saturday 5 December 2026, 13:28 to 13:43)

Vertical 3's step 9, `compose/librechat-brand/`. It was tried in a throwaway LibreChat on a port and a database
of its own, with a second MCP server writing to a scratch database. The demo stack was not restarted.

- Building the chat's image through Compose: about a second, with the layer cache or without it. The base is
  the digest in the table of image digests above, already on this laptop. A laptop that holds another
  `librechat:latest` pulls it once.
- **LibreChat's theme is not all variables**, as the kick-off page assumed. v0.8.7 has its gray scale and its
  theme colours as variables, and a third set read as `hsl(var(--name))`. But 66 gray and 37 green utility
  classes have the colour compiled in. The stylesheet sets the variables and overrides the few such classes
  seen on the demo's screens. A screen off the demo's path may still show a stock gray.
- **A stylesheet cannot switch the dark theme on.** The dark styles hang on a class that LibreChat's own code
  puts on the page, from a key in the browser's storage. The image's page sets that key before the app starts:
  one line of script, the only part of the restyle that is not a stylesheet.
- **LibreChat lets a browser keep a stylesheet for two days** (`max-age=172800`). The three links carry a hash
  of the stylesheets' contents, so a changed look shows at the next load.
- **From a worktree, Compose puts the build context in the primary checkout**: two folders up from the stack's
  directory, which is the primary's `vendor/`. The image was built from the worktree with `docker build`, and
  through a Compose file of the same two keys.
- Not done: our logo and favicon in place of LibreChat's (there is no square mark yet); the build with the
  network off; the demo stack started from the new image, which is a person's `./scripts/up.sh`.

## The weather arm (Saturday 5 December 2026, 13:30 to 14:20)

Vertical 1, step 6. Temperature, wind at 100 m and solar radiation for Hamburg, Berlin and Munich, from
Open-Meteo's Previous Runs API (`_previous_day1`: the value as forecast the day before, never as measured; CC BY
4.0). Shown to Timestral as nine known covariates over the context and the delivery day. The weather helps:
MAE 19.9 against 21.2 without it over the year (-1.29, 90% interval [-1.96, -0.63], beats), and 26.7 against
29.4 on the last 60 days (-2.74, [-4.21, -1.25], beats). The q10-q90 band holds 78.4% of the year's prices.

| What | Time | Notes |
| --- | --- | --- |
| `scripts/pull_weather.py`, three cities | a few seconds | 2025-09-25 to today, every 15 minutes, no gap from 25 September |
| `scripts/load_weather.py` to Cloud | a few seconds | nine `WX_` series, 37,048 rows each, up to 15 October 21:45 UTC |
| `scripts/local_timestral_weather.py --days 337`, on the laptop's GPU | 8 min 39 s | batches of 16 days of the same length, so no day sees the weather of D+1 |
| `price_forecast --load-local ... --arm with_weather` | 2 min 24 s | stored as `model = 'timestral-209m-local-weather'` |
| `price_forecast --days 337 --arm with_weather` | 5 min 3 s | scores both arms; no model call |

- **Made on a laptop, not in SQL.** Cloud has no `aiForecastMultivariate`, and `sql/forecast_weather.sql` takes one
  weather series. The arm is the same weights through the `timestral` package's `known_covariates`.
- **Not tuned.** Three cities and three variables, chosen before the first run and run once.

## The loop on the remote ClickHouse (Saturday 5 December 2026, 14:05 to 14:20)

Vertical 3, after its steps 3 to 5. The remote is ClickHouse Cloud: three replicas, no `aiForecast`.

- `uv run pytest`, 121 tests: 16 s on the local ClickHouse, 110 s on the remote. One write and one read there:
  0.7 s.
- **The connection to the remote drops now and then**: "Connection reset by peer" in 3 of 8 test runs.
  `hack/clickhouse.py` now sends a statement again, up to three sends.
- **A write sent twice lands twice, unless it carries a token.** With one `insert_deduplication_token` on both
  sends, the remote keeps one row, for a plain `INSERT` and for the gate's `INSERT ... SELECT`. The local
  ClickHouse takes the token and keeps both rows. So a write is sent again only to the remote.
- A row could be read straight after it was written, 40 times of 40. Sequential consistency is off on the
  remote, so that is what was seen, not a promise.
- **The same day gives other euros from the two forecasts.** For 15 October, `midday_to_evening`: median
  1,220.96, low 396.19, high 2,670.20 from `aiForecast` in the local SQL; 1,221.38, 393.97 and 3,011.48 from the
  laptop-made rows on the remote (`timestral-209m-local`). `night_to_morning` has a low case of 35.42 against
  -0.83: not flagged from one, flagged from the other. Why they differ was not looked into.
- **The rule flags 104 of the 337 stored development days**, taking the action with the best median: 86 of
  them between 13 November and 28 February, none from May to September. On 102 of the 104 every action but `hold`
  is flagged. Flagged days earned 458 EUR a day on average and lost money on 4; the others 1,365 EUR and 1.
  Always taking the highest low case earns 317,969 EUR, below the best single action's 325,508 EUR.
- **The planner did not hold on a flagged day**, in 7 flagged days tried at low effort, with the task text of
  before or after this change: it proposed the action with the best median each time. The three days with the
  worst low case for their median were among them.
- One agent run on the remote with the checker: 9 to 11 s and 1 to 2 cents. The note on a flagged proposal
  takes about 2,100 output tokens and up to 15 s; on a sound one, about 700 and 5 s.
- Not run: an approval on the remote from this change; a drop during a real write, which only the tests make.

## One kept connection to ClickHouse (Saturday 5 December 2026, 14:45 to 14:56)

`hack/clickhouse.py` opened a connection for every statement. It now keeps one open, for each thread its own.
All on the laptop, at the venue, against the remote ClickHouse unless it says local.

- **The test run on the remote: 147 s and 121 s before, 57 s and 57 s with the kept connection, 49 s and 48 s
  with `async_insert=0` on writes as well.** Two runs each, within fifteen minutes. Earlier runs of the old code
  took between 100 and 196 s, so one pair says little and two say a halving.
- A statement on the kept connection: `SELECT 1` takes 0.04 s. A one-row insert takes 0.15 s with the server's
  default (`async_insert=1`, which waits for the server to flush) and 0.10 s with `async_insert=0`.
- A write sent twice with one token still lands once on the remote with `async_insert=0`, for an insert with
  data and for an insert from a select. The local server keeps both, as before.
- The local test run is the same with and without: 17 s each way at the time, 6 to 7 s a few minutes later.
- The slowest test left on the remote is `test_steps_for_stores_once`, 10 to 15 s: it stores 96 rows in 96
  statements (`hack/price_forecast.py`, vertical 1's). Was 21 s.
- Not run: a server that closes the kept connection by itself between two statements. The tests close it from
  this end; the idle limit of 5 s is under both servers' 10 s and 30 s.

## The held-back days (Saturday 5 December 2026, 14:50 to 15:15)

`PREREG-PRICES.md` in force (#37). Then, on ClickHouse Cloud:

| What | Time | Notes |
| --- | --- | --- |
| `load_prices.py --held-back` | 1.6 s | `PRICE_DE_LU` to 5 Dec 22:45 UTC, 41,380 rows, no gap |
| `load_weather.py --held-back` | a few seconds | nine `WX_` series to 5 Dec 23:45 UTC, 41,952 rows each (#40) |
| 51 days, arm `with_weather`, laptop GPU | 2 min 43 s | `scripts/local_timestral_weather.py --last 2026-12-05 --days 51` |
| 51 days, arm `prices_only`, laptop GPU | under 3 min | the same with `--no-weather` |
| `--load-local`, then `--days 51` scored | about 30 s per arm | |

| 16 Oct to 5 Dec, 51 days, 4,900 quarter-hours, EUR/MWh | prices only | with weather | yesterday | a week before |
| --- | --- | --- | --- | --- |
| Mean absolute error | 36.76 | 39.48 | 55.26 | 86.33 |
| Inside q10-q90 (80% expected) | 73.9% | 70.3% | | |

- **Surprise:** the weather loses on the held-back days, +2.72, 90% interval [+0.69, +4.97], where it won on the
  year (-1.29). The agent and the backtest read `prices_only`, the default of `price_forecast.steps_for`.
- Exploratory, not in `PREREG-PRICES.md` (#43): the forecast's chosen action is hindsight's on 29 of 51 days and
  keeps 43,989 EUR of hindsight's 48,233; the naive `midday_to_evening` keeps 12,136.
- The weather file had no gap to 5 December: it was pulled on the day.

## One forecast for tomorrow, made here and stored on Cloud (Saturday 5 December 2026, 15:50 to 15:55)

For the demo's question about tomorrow. Cloud has no `aiForecast`; the stack on Alex's laptop has it. So the
4,096 prices up to 5 December 22:45 UTC were read from Cloud and handed to `aiForecastMultivariate` on port 8125
as a literal: the `SELECT` of `sql/forecast_weather.sql` with no weather, and nothing written to the local
ClickHouse. The 96 steps were then stored on Cloud with `price_forecast --load-local`.

| What | Time | Notes |
| --- | --- | --- |
| Reading 4,096 prices from Cloud | 0.8 s | 24 Oct 07:00 to 5 Dec 22:45 UTC, no gap |
| One forecast of 96 steps, the model service on CPU | 0.9 s | timed on 5 December's history, with the start of Python |
| `--load-local --model timestral-209m`, one day | not timed | delivery day 2026-12-06, arm `prices_only`, 96 rows |

- **Two code paths are now stored side by side.** Delivery day 6 December is `timestral-209m`, from the model
  service (revision `9874d25`). Every earlier day is `timestral-209m-local`, from `scripts/local_timestral.py`.
  The weights and the context are the same.
- **The two do not agree to the decimal.** The same method on 5 December, against the day stored there: the
  median differs by 4.92 EUR/MWh on average and by 18.00 at most over 96 steps, on medians of 227 to 348. Why
  was not looked into.
- 6 December has no `with_weather` arm.
- The backtest is not touched: its last day is the last whole day of prices, 5 December.
- `tools.get_forecast` then answered on Cloud for 6 December and for 3 December, with the proposal tables in a
  scratch database, `hack_rehearsal`. On 6 December every action but `hold` loses money in the low case; the
  best median is `night_to_evening`, 544 EUR, with a low case of -88.
- **Surprise, just before:** the chat's MCP server, started at 14:51, still read the local ClickHouse after `.env`
  was pointed at Cloud at 15:21, because `.env` is read once, at start. The chat said it could forecast up to
  16 October only. The server was started again at 15:47, then LibreChat.
- The script that did this was a one-off and is not in the repo.
