# Ahead of Time: forecast, then prescribe

Plumbing for the Mistral × ClickHouse hackathon (Paris, 5 December 2026). The idea is not chosen yet; this repo
proves the loop on one laptop so that Saturday's work is the idea, not the setup.

`HANDOFF.md` holds the rules, the loop to prove, the milestones and the working rules. Read it first.
`docs/handback.md` is where things stood on Friday evening: what broke, and what is left for Saturday, in order.
`AGENTS.md` holds the rules for changing this repo, for people and for agents; see "Changing the repo" below.
`docs/architecture.md` is one page on how the parts fit, with a diagram.

## From a fresh clone

For a team member who has this repo and nothing else. The repo is private on GitHub
(`beverage/mistral-hackathon`), so you need an invitation to it first. In order:

1. Check "What you need" below: Docker with 16 GB, `uv`, and the ports free.
2. Put your Mistral key in the shell you will work in. It goes into no file.

   ```bash
   export MISTRAL_API_KEY=...
   ```

3. Start both stacks and check them. The first start takes 4 to 20 minutes and several GB.

   ```bash
   ./scripts/up.sh
   ```

   ```bash
   ./scripts/check.sh
   ```

4. Get the test data: 413 MB, about a minute. `--accept-terms` is your tick under the source's terms of use
   (see Test data).

   ```bash
   uv run python -I scripts/pull_pegel_history.py --accept-terms
   ```

   ```bash
   uv run python -I scripts/load_series.py
   ```

5. Start our MCP server in a terminal of its own and leave it running. Then restart LibreChat, which connects
   to the server only when it starts.

   ```bash
   uv run python -m hack.server
   ```

   ```bash
   docker restart agentic-data-stack-librechat-1
   ```

6. Try it.

   | Command or address | What it shows |
   | --- | --- |
   | `uv run pytest` | 44 tests, about 6 s, no call to Mistral |
   | `uv run python -m hack.agent` | One agent run: a forecast, a proposal, a trace. Two calls to Mistral |
   | `uv run python -m hack.decide` | The pending proposals; see Proposals and the approval gate |
   | `http://localhost:3080` | LibreChat; see Chat surface |
   | `http://localhost:3000` | Langfuse, with the traces of your own runs |

- **Nothing is shared between laptops.** `up.sh` generates the logins and the Langfuse keys on each machine
  (`vendor/agentic-data-stack/.env`), so each person sees only their own traces and proposals.
- **Step 4 loads the development period only**, up to 15 October 2026. The backtest's result on the held-back
  period needs one more load; see Backtest.
- **Tried on one kind of machine only**: an Apple Silicon Mac with Docker Desktop. On Linux, LibreChat will
  probably not reach the MCP server of step 5 as configured; the rest should work.
- A fresh pull may bring newer images than the ones this was tested with. The digests of 3 December are in
  `docs/timings.md`, M0.

## What you need

- macOS or Linux with Docker (Desktop or OrbStack) and Compose v2.24 or newer.
- Docker memory set to 16 GB. The forecast stack alone wants about 8 GB.
- `git`, `uv`, `curl`, `openssl`.
- `MISTRAL_API_KEY` exported in the shell. It is written to no file: our code reads it from the environment,
  and `up.sh` passes it to LibreChat.
- These ports free on loopback: 3000, 3030, 3080, 3081, 5432, 5433, 6379, 7700, 8000, 8001, 8091, 8123, 8125,
  8765, 9000, 9090, 9091, 27017.

## Bring everything up

```bash
./scripts/up.sh
```

```bash
./scripts/check.sh
```

`up.sh` clones the two upstream repos into `vendor/` at pinned commits, generates the stack's secrets, then starts
both stacks. The first start builds two images and downloads the Timestral weights; allow 20 minutes and several
GB. A later start from stopped stacks took 83 s on Friday, when the forecast stack's part (54 s) still included a
rebuild; without one that part takes 11 s. `check.sh` runs one forecast through SQL and confirms that every
published port is loopback only.

**`up.sh` builds a forecast image only when it is missing.** A build asks the registry what its base images are
that day, so it needs the network and can bring a newer ClickHouse. On Friday evening, when `up.sh` still built
on every start, that moved 26.8.54.12 to 26.8.55.16, with a 235 MB download and without a word. Now a plain start
uses the images on the machine and prints the ClickHouse version it brought up. To build both forecast images
again, on that day's base images:

```bash
./scripts/up.sh --build
```

The backtest's table came out the same on 26.8.55.16; see `docs/timings.md`, "Cold start".

```bash
./scripts/down.sh
```

`down.sh` stops both stacks and keeps their data and the cached weights.

## What runs where

| Service | Address | From |
| --- | --- | --- |
| ClickHouse with the forecast functions | `http://127.0.0.1:8125` | forecast repo |
| Timestral model service | `http://127.0.0.1:8091` | forecast repo |
| Langfuse | `http://localhost:3000` | Agentic Data Stack |
| LibreChat | `http://localhost:3080` | Agentic Data Stack, with `config/librechat.yaml` |
| LibreChat admin panel | `http://localhost:3081` | Agentic Data Stack |
| The stack's own ClickHouse (Langfuse's data) | `http://127.0.0.1:8123` | Agentic Data Stack |
| Our MCP server, when started | `http://127.0.0.1:8765/mcp` | `hack/server.py` |

There are two ClickHouse servers on the laptop. The forecast functions (`aiForecast` and friends) exist only in
the one on 8125.

A third is remote: ClickHouse Cloud, shared by the team, which our code uses in place of the one on 8125 when
`CLICKHOUSE_URL` is set. It cannot forecast. `docs/where-things-are.md` says what is on the laptop, what is
remote, and which of them a command talks to.

## Test data

The flow test's default series is the Rhine water level at Kaub (`HANDOFF.md`, section 7), with three gauges
upstream of it: Maxau, Worms and Mainz. Each has water level (`W`, cm) and discharge (`Q`, m³/s) every 15 minutes.

```bash
uv run python -I scripts/pull_pegel.py
uv run python -I scripts/pull_pegel_history.py --accept-terms
uv run python -I scripts/load_series.py
```

| Script | What it does | Where it lands |
| --- | --- | --- |
| `pull_pegel.py` | Saves the API's last 31 days, unchanged, with a manifest | `data/raw/pegelonline/<UTC time>/`, committed |
| `pull_pegel_history.py` | Downloads everything since 1 January 2000 (413 MB, 35 s) | `data/history/pegelonline/`, git-ignored |
| `load_series.py` | Loads the history into ClickHouse, **up to 15 October 2026 only** (28 s) | table `hack.points` on port 8125 |

- **Source:** PEGELONLINE, the German waterways administration (WSV), `https://www.pegelonline.wsv.de`. No key.
- **Licence:** Datenlizenz Deutschland Zero 2.0 (`DL-DE->Zero-2.0`), per PEGELONLINE's terms of use of
  21 May 2024, read on 3 December 2026. Copying, changing, combining and passing on are allowed, for commercial
  use too, with no attribution required. The history download asks you to accept those terms; that is what
  `--accept-terms` means.
- **Quality:** the readings are unchecked raw data, and WSV accepts no liability for them.
- **Held back:** readings after 15 October 2026 are the backtest's unseen period (`HANDOFF.md`, M5). Nothing is
  tuned on them, and nothing runs on them before `PREREG.md` is in force. The loader skips them unless given
  `--held-back`, so they are on disk but not in the database (see Backtest).
- `./scripts/down.sh --volumes` deletes `hack.points`. Run `load_series.py` again afterwards.

## Forecast from SQL

One query fetches a series' recent readings and returns Timestral's quantile forecast:

```bash
curl -sS 'http://127.0.0.1:8125/?param_series=KAUB_W&param_asof=2026-10-08%2003:00:00&param_context=4096&param_horizon=96&param_step_s=900' --data-binary @sql/forecast.sql
```

It returns one row per future step: median, 10% and 90% quantiles, and the 1% and 99% tails. The model service
accepts at most 8,192 readings of history and 256 steps ahead. `uv run python scripts/time_forecast.py` times it
across context lengths and horizons; results are in `docs/timings.md`.

## Agent loop

Mistral Large 4 reads a forecast and proposes one action from `config/actions.toml`. It needs `MISTRAL_API_KEY`,
exported in your shell or set in `.env`; every `hack` command reads `.env` itself.

```bash
uv run python -m hack.agent
uv run python -m hack.agent --runs 5 --effort low
```

- The model has two tools. `get_forecast` returns the forecast for the series and time the run was started
  with; the model can change neither. `propose_action` stores an action id, a reason and the figures it relied
  on as a pending proposal.
- A proposal is stored only if the action is in the catalogue and every figure is one the model was shown.
  Otherwise the model is told why and may try again, up to six model calls.
- `--effort` is Large 4's reasoning effort: `low`, `medium` or `high` (its default). Low takes about 4 s a run,
  high about 19 s.
- Each run prints the address of its Langfuse trace. `--tag NAME` tags the trace.

## Proposals and the approval gate

A model can propose. Only a person can approve, and only an approved proposal runs, as a dry run.

```bash
uv run python -m hack.decide
uv run python -m hack.decide p-1a2b3c4d approve
uv run python -m hack.decide p-1a2b3c4d reject --note "too uncertain"
```

The first form lists pending proposals; with an id alone it shows one. Approving records who (`--by`, default
your login name) and when, then writes the dry run to the action log. Nothing leaves this machine.

| Piece | File | What it may do |
| --- | --- | --- |
| The model's tools | `hack/tools.py` | `get_forecast`, `propose_action`, `get_proposal`. Nothing else. |
| MCP server | `hack/server.py` | The same three tools over MCP: `uv run python -m hack.server` |
| The person's command | `hack/decide.py` | Approve or reject. Refuses when not run from a terminal. |
| Tables and the gate | `hack/store.py`, `sql/proposals.sql` | `forecasts`, `proposals`, `decisions`, `action_log` in database `hack` |

- **The gate** is one SQL statement in `hack/store.py`: the action-log row is inserted by a `SELECT` that reads
  the `decisions` table. With no recorded approval it selects nothing.
- **Status is derived, not stored.** A proposal is `pending` until `decisions` has a row for it, then `approved`
  or `rejected`, and `executed` once `action_log` has its dry run. All four tables are append-only.
- **What the terminal check is not:** authentication. Anyone with a shell on this laptop can decide, and `--by`
  is whatever they type. It stops a script or a tool call from deciding in passing.

```bash
uv run pytest
```

The tests prove the gate against the real ClickHouse, in a scratch database `hack_test` that they create and
drop: a pending or rejected proposal cannot be executed, an approved one runs once, and neither the MCP server
nor the agent has a tool that decides or executes.

## Tracing

Every agent run is one trace in Langfuse. Open the address the run prints, or `http://localhost:3000`; the login
is in `vendor/agentic-data-stack/.env` (see Secrets).

| In the trace | What it is | Written by |
| --- | --- | --- |
| `agent-run` | The run: series, time and effort in; proposal id and action out | `hack/agent.py` |
| `mistral-chat`, one per model call | A generation: messages, answer, token counts, reasoning effort | `hack/agent.py` |
| `get_forecast`, `propose_action` | The tool calls, with arguments and results | `hack/tools.py` |
| `timestral-forecast`, inside `get_forecast` | The forecast: model, horizon, context and a summary of the result | `hack/forecast.py` |
| score `human_decision` | `approved` or `rejected`; the comment says who, when and what the dry run logged | `hack/decide.py` |

- The proposal row keeps its trace id (`proposals.trace_id`), which is how `hack.decide` finds the trace.
- The decision is a score, not a step in the tree. Anything added to a finished trace becomes a second root
  there; a score leaves the trace as it was.
- To score how a decision turned out, later:

```bash
uv run python -m hack.score p-1a2b3c4d outcome 0.8 --comment "level fell 9 cm, as forecast"
```

- **Where traces go** is three lines in `.env`: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`.
  `up.sh` fills them in for the local Langfuse. For Langfuse Cloud, replace all three with your project's values.
- `LANGFUSE_TRACING_ENABLED=false` sends nothing; the tests set it. If Langfuse is down, nothing fails: the work
  goes on, the traces are lost, and each command waits about 3 s on exit.
- Tool calls through the MCP server are traced one trace per call, not one per conversation.
- This Langfuse answers 404 on the old read endpoints. To read traces from code, use
  `/api/public/v2/observations?traceId=...` and `/api/public/v3/scores?traceId=...`.

## Chat surface (LibreChat)

LibreChat is the demo surface (Alex, 4 December 2026). It can talk to Mistral Large 4 and call our three MCP
tools. A chat can ask for a forecast and file a
proposal; it cannot approve one. That stays with `hack.decide` in a terminal.

| Piece | File | What it does |
| --- | --- | --- |
| LibreChat's config | `config/librechat.yaml` | The stack's own file plus two blocks marked `ADDED`: the Mistral endpoint and our MCP server |
| Compose override | `compose/stack.override.yml` | Mounts that file, points `CONFIG_PATH` at it, passes `MISTRAL_API_KEY` from the shell |
| MCP server | `hack/server.py` | Answers the container under the name `host.docker.internal`, on its own port only |

The order matters twice. Our MCP server needs the forecast stack's ClickHouse, so it starts after `up.sh`.
LibreChat connects to the MCP server only when LibreChat starts, so it is restarted last. After Docker itself
restarts, the forecast stack stays down until `up.sh` runs, while LibreChat comes back on its own.

```bash
./scripts/up.sh
```

```bash
uv run python -m hack.server
```

```bash
docker restart agentic-data-stack-librechat-1
```

`check.sh` prints a note when the MCP server is not running. Restart LibreChat again whenever the server was
restarted.

Then, in the browser (the login is in `vendor/agentic-data-stack/.env`, see Secrets):

1. Open `http://localhost:3080` and sign in.
2. In the model menu choose **Mistral**, then `mistral-large-4`.
3. Under the message box open **MCP Servers** and tick **hack**.
4. Ask, for example: "Get the forecast for KAUB_W for the next 48 hours and propose one action."
5. Decide on the proposal in a terminal: `uv run python -m hack.decide`.

**Tested with one chat** (Alex, 4 December 2026, 14:43): the model called `get_forecast` and `propose_action`, the
proposal was stored as pending with `proposed_by = mcp`, and the answer took 32 s with three calls to Mistral.
At 15:52 Alex approved that proposal with `hack.decide`; the dry run and the score on its trace were recorded.

- The forecast starts from the newest reading in the database, not from the wall clock.
- The MCP timeout is 60 s (`timeout` in `config/librechat.yaml`). A forecast takes about half a second.
- A chat is traced twice, in the same Langfuse project: LibreChat sends one trace of the conversation turn
  (`AgentRun`, tags `librechat` and `agent`, with the Mistral calls and their token counts), and our server
  sends one trace per tool call. Nothing ties them together.
- **The model in the chat does not see the cost table.** That is in the task text of `hack/agent.py`, not in the
  MCP tools. So a chat reasons about the level alone, and it is not the agent the backtest measured.
- **The first word of each piece of the answer is missing** in the chat ("got the forecast" for "I got the
  forecast"). Mistral sends the last piece of its reasoning and the first piece of the answer in one streamed
  delta, and LibreChat drops it. The reasoning cannot be switched off for this model. Not fixed; see
  `docs/timings.md`, M6, for what is left to try.
- The chat's reasoning effort is low, as in `hack/agent.py` (`addParams` in `config/librechat.yaml`). It was set
  after the one tested chat, which ran at the model's default, high. No chat has been sent since.
- The model copied all 41 forecast figures into the proposal, which made that one call take 23 s.
- No conversation titles are generated (`titleConvo: false`), so one message is one run.
- Without `MISTRAL_API_KEY` in the shell that runs `up.sh`, LibreChat starts with no Mistral key. `up.sh` prints
  a note and `check.sh` fails on it.

## Backtest

`PREREG.md` fixes what the backtest measures and what counts as better. It has been in force since
4 December 2026 (commit `10d4d47`), and the held-back run was made once under it. The result:

| | On the held-back period, 16 October to 1 December 2026 |
| --- | --- |
| Forecast, 24 hours ahead | Timestral beats "tomorrow equals today": 8.5 cm mean error against 11.0 cm |
| Forecast, 48 hours ahead | No clear difference: 17.2 cm against 19.8 cm, and the interval on the difference includes zero |
| Decision | Default 37,290, agent 37,095, perfect hindsight 32,580 (EUR per 40' container, 47 mornings). The agent captured 4% of the achievable gain, with no false alarm |

The printed tables are in `docs/backtest-held-back.txt`; the reading of them is in `docs/timings.md`. **The
held-back period is used up for this series.** Develop on readings up to 15 October only, which is what the
commands without `--held-back` do.

```bash
uv run python -m hack.backtest --held-back --detail
```

This prints the held-back table again from the kept answers, in about 2 s, with no call to any model. On another
machine the forecasts are made again first, about 80 s; they come out the same.

`PREREG.md` lets a newer download extend the held-back period, so after newer readings are loaded this command
covers more days, and the agent has no answer yet for the new mornings (`--agent` asks). To print the table of
4 December again whatever has been loaded since:

```bash
uv run python -m hack.backtest --held-back --first-run --detail
```

```bash
uv run python -m hack.backtest
uv run python -m hack.backtest --days 30 --until 2026-08-15 --agent --detail
```

Both run on the development period, as a check of the harness. The first covers the year up to 13 October 2026:
1,449 forecasts, about 14 minutes the first time and a few seconds after that. The second covers the 30 days up to
15 August, asks the agent on each morning (about 13 s a run) and prints one line per decision time.

| Layer | What it compares | Where |
| --- | --- | --- |
| 1. Forecast | Timestral's median against persistence ("tomorrow equals today") and drift, 6 to 60 hours ahead: mean absolute error, pinball loss, and how often the outcome fell inside the 80% and 98% intervals | `hack/backtest.py` |
| 2. Decision | What three policies would have paid: the default action every day, the agent's proposal, perfect hindsight. Then the share of the achievable gain the agent captured, and its false alarms | `hack/policies.py` |

- **Cut-off times** are 05:00, 11:00, 17:00 and 23:00 local time on every day whose 64-hour forecast window lies
  within the data. 05:00 is the decision time.
- **"Beats" and "loses"** come from a 90% interval on the difference in error, from a bootstrap over blocks of five
  days. Anything else is "no clear difference".
- **The cost model** is `config/costs.toml`: a surcharge per band of the level on the loading day, from a carrier's
  published notice. The agent's task text states the same figures. Changing it changes the agent's prompt, so
  the kept answers no longer match and `--agent` would ask again.
- **The agent is asked once per decision time**, and only with `--agent`. Its answers are kept in
  `data/cache/agent/` and committed. Its proposals go to the database `hack_backtest`; nobody decides them.
- **Forecasts are kept** in `data/cache/forecast/` (git-ignored), so printing the table again calls no model. Delete
  that folder after reloading a series.
- **Each run is one Langfuse trace** tagged `backtest`, with a span per forecast made. Each agent run is a trace of
  its own with the same tag.

How the held-back run was made:

```bash
uv run python -I scripts/load_series.py --held-back KAUB_W
uv run python -m hack.backtest --held-back --agent --detail
```

Both refuse if `PREREG.md` is not in force or has uncommitted changes. The database now holds the Kaub level up to
3 December; a plain `load_series.py` takes the held-back readings out again.

## Changing the repo

One task, one worktree, one pull request, merged when CI is green and without a review. It is the process of
the last hackathon, where it worked. `AGENTS.md` is the page agents read; `docs/decisions/` holds the decisions.

1. Make a worktree in a sibling folder: `git worktree add ../mistral-hackathon-<task> -b <task>`. It shares the
   primary checkout's stacks, `.env` and `vendor/`. `up.sh` and `down.sh` refuse to run from it; `check.sh` and
   the tests run there.
2. Work, then `uv run pytest`. Each test run has a scratch database of its own, so worktrees do not collide.
3. Open a pull request. CI runs one job, `check`: the guard over every tracked file, then the tests against a
   plain ClickHouse.
4. Green means merge.

| Piece | Where | What it does |
| --- | --- | --- |
| Guard | `scripts/guard.py` | Finds keys by their shape, and secrets this machine holds by their value: the Mistral key in the shell, the values in `.env` and in the stack's `.env`. For an agent's edit tools it also refuses `.env` files, `vendor/` and `PREREG.md`, any edit on `main`, and a second agent session in one checkout within 10 minutes |
| Agent hooks | `.claude/settings.json`, `.codex/hooks.json` | Run the guard before each edit and each shell command of an agent, and before each call to teamroom |
| Pre-commit | `.githooks/pre-commit` | Runs the guard on the staged files. `scripts/bootstrap.sh` switches it on, so `up.sh` does |
| CI | `.github/workflows/ci.yml` | The `check` job, on every pull request and every push to `main` |
| Rule for `main` | `.github/rulesets/main.json` | Pull requests only, `check` required, no approval. **Not turned on** |
| Decisions | `docs/decisions/` | One short file per decision that binds someone else |
| Teamroom | `.mcp.json`, `.codex/config.toml`, the last section of `AGENTS.md` | Shows an agent session which files other sessions are changing, on this laptop and on teammates'. VassoD's tool: `npm install --global teamroom`, then `teamroom join` once with the team's link |

- **`main` is not protected on GitHub.** GitHub refuses the rule, and auto-merge, on a private repo on the free
  plan ("Upgrade to GitHub Pro or make this repository public"). Until one of the two changes, the hooks keep
  agents off `main` on each laptop, and people keep off it by agreement. To turn the rule on then:
  `gh api -X POST repos/beverage/mistral-hackathon/rulesets --input .github/rulesets/main.json`.
- **The guard holds agents, not people, and only their edit tools.** A shell command can still write anywhere.
- **Until Saturday changes go straight to `main`**, with no pull request (Alex, 4 December, 16:58). An agent's
  edit tools are refused in a checkout on `main` all the same. The agent edits in a worktree and `main` is
  fast-forwarded to its branch, or its person sets `GUARD_ALLOW_MAIN=1` in the environment the agent starts from.
- **Tried on Friday:** every refusal of the hook, in this checkout and from a worktree; the pre-commit hook
  refusing a staged key; the tests against a plain ClickHouse, 26.3 and 26.8; two test runs at once; the stack
  scripts refusing from a worktree. Figures are in `docs/timings.md`.
- **CI's first run** was the push of this work, at 16:48: green in 50 s, 41 tests passed and 1 skipped.
- **Not tried:** a pull request; the Codex hooks (Codex is not installed here); the rule for `main`;
  teamroom from inside a worktree.

## Upstream repos

| Repo | Pinned commit |
| --- | --- |
| `clickhouse/clickhouse-timeseries-ai` | `8ea3402` |
| `ClickHouse/agentic-data-stack` | `8da0a6b` |

`vendor/` is git-ignored and stays unmodified; `bootstrap.sh` fails if a tracked file there has changed.
Customise with override files in `compose/`, or with copies, never by editing `vendor/` in place.

The hosts have not said that either repo is the hackathon's starter kit.

## Secrets

- `.env` holds our own keys and is git-ignored. `up.sh` writes it (through `scripts/make_env.sh`) with the local
  Langfuse project keys, copied from the stack's `.env`, and leaves an existing `.env` alone. `.env.example`
  lists the names. If the stack's `.env` is ever regenerated, delete `.env` and run `scripts/make_env.sh` again.
- `MISTRAL_API_KEY` is in no file. It lives in the shell. The LibreChat container receives it as an environment
  variable, so `docker inspect` on that container shows it.
- `vendor/agentic-data-stack/.env` is generated by `up.sh` and holds the stack's passwords, the Langfuse project
  keys and the login for Langfuse and LibreChat (`LANGFUSE_INIT_USER_EMAIL`, `LANGFUSE_INIT_USER_PASSWORD`).
- The Compose wrappers in `scripts/lib.sh` stop shell variables from overriding that file. Without this, an
  `OPENAI_API_KEY` set in your shell is passed into the stack's `rag_api` container.
- `scripts/guard.py` keeps all of these out of agents' tool calls and out of commits; see "Changing the repo".

## Rules that shape the code

From `HANDOFF.md`, section 6: only Timestral forecasts (TimesFM is refused by `scripts/lib.sh`); every published
port is loopback only; nothing has an effect outside this machine; everything built before the event is listed in
`docs/prep-log.md`; every timing and surprise goes into `docs/timings.md`.
