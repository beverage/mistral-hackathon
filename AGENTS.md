# AGENTS.md

Read this page at the start of every session, then the code you touch. Claude Code and Codex both read this file.
`README.md` says how to start everything. `docs/architecture.md` says how the parts fit, on one page.
`docs/handback.md` says where the work stands and what is left.

## What this repo is

The plumbing for a forecast-then-decide loop, for the "Ahead of Time" hackathon (Mistral and ClickHouse, Paris,
Saturday 5 December 2026). A series in ClickHouse, a Timestral forecast from SQL, Mistral Large 4 proposing one
action from a fixed catalogue, a person approving it in a terminal, a dry run recorded, a trace in Langfuse.
LibreChat is the chat surface. The series is the day-ahead price of Germany-Luxembourg, `PRICE_DE_LU`.

## Seven rules

1. **Done means run.** Every change names the check that proves it: a test, or a run against the stacks. Report
   each check as *passed* or *not run*. Run `uv run pytest` before saying done, and `./scripts/check.sh` as well
   when you touched `compose/`, `config/` or `scripts/`.
2. **One agent session per worktree, never on main.** `git worktree add ../mistral-hackathon-<task> -b <task>`
   (a sibling folder, not inside the repo), work there, open a pull request. It merges when CI's `check` job is
   green; nobody reviews it. Merging is your person's word: offer it, do not do it unasked. The guard hooks hold
   you to the worktree and block secrets.
3. **Secrets live in the shell or in `.env`, filled by a person.** Never in files, commands, commits or chat.
   Agents do not write `.env`. Name a secret; never print its value.
4. **The model proposes, a person approves.** No model gets a tool that approves, rejects or executes. The
   approval is `hack/decide.py`, run by a person in a terminal; agents do not run it. An approved action lands
   in a table and a readable message. No emails, webhooks, orders or posts: dry runs only.
5. **`PREREG.md` is in force.** Nothing is tuned on readings after 15 October 2026: no prompt, no threshold, no
   cost table. Agents do not edit the file; a change is Alex's to make, listed in its section 10.
6. **`vendor/` is never edited.** It holds the two upstream repos at pinned commits. Customise through
   `compose/stack.override.yml` and `config/`.
7. **Loopback only, Timestral only.** Every published port binds to 127.0.0.1. The forecast model is Timestral
   (TimesFM's weights are non-commercial), and the language model is `mistral-large-4`.

Also from `HANDOFF.md`, section 6: keep every part small enough that two people can change it at 15:00 on
Saturday; do not fake a planning or ordering system we do not have; do not copy code from other participants'
repos; ask Alex before installing system software, spending more than a few euros on API calls or making the
repo public.

**Prior work and our own data are allowed** (the hosts, Saturday 5 Dec; relayed by Alex at 10:33). So the idea's
product logic and a demo UI may be built now. What existed before 10:30 is under the tag `pre-event` and listed
in `docs/prep-log.md`: say so when asked what was brought.

**Changes go through pull requests now**, as rule 2 says. The direct pushes to `main` that Alex allowed "until
Saturday" (4 Dec, 16:58) are over.

**The idea is day-ahead electricity prices and a battery** (Alex, 5 Dec, 11:27): European day-ahead prices from
public data, a price forecast, and one action for the battery proposed for a person to approve. The customer is a
battery operator with 10 MWh. The battery is in Germany-Luxembourg (12:05), and France is cut (Quentin, 13:56):
`PRICE_FR` is neither forecast, scored nor backtested. There is no fallback: the Rhine idea and the Texas plant
room are dropped, and nobody works on them. `hack/backtest.py` is Kaub's pre-registration in code: the prices
backtest goes in a file of its own, under `PREREG-PRICES.md`. `GLOSSARY.md` has the words: zone, action, policy.

**Cutoffs on the day:** not set yet. Alex writes them on this line.

**Decisions** that constrain someone else or reverse a direction get one short file each in `docs/decisions/`
(its README has the format). Not every choice: details go in the code. Check the titles there when your work
touches someone else's. Timings and surprises go in `docs/timings.md`.

## Five verticals

The work is split in five (Alex, 5 Dec, 11:47; owners named at 12:08). Each vertical has one owner and its own
files, so two sessions never write the same file. Your person tells you which vertical you are in.
`docs/spec/verticals/` has one kick-off page per vertical, and the signatures the verticals share: read yours
before you start.

| Vertical | Owner | Owns | First deliverable |
| --- | --- | --- | --- |
| 1. Data and forecast | Quentin | The price series of Germany-Luxembourg (`scripts/pull_prices.py`, `scripts/load_prices.py`). The daily forecast stored in `forecast_steps` and its error against "same quarter-hour yesterday" and "a week before": the forecast SQL in `sql/` and a driver of its own in `hack/`. Weather as the next input, once the first error table exists | A stored forecast on `PRICE_DE_LU`, with its error on development days |
| 2. Product and evaluation | Sami | The battery and its fixed list of actions: `config/battery.toml`, `hack/battery.py`. The prices backtest, in a file of its own: euros for the four policies (naive, forecast-only, agent, perfect hindsight), with the misses. `PREREG-PRICES.md`, which Alex puts in force | Naive and perfect-hindsight euros on German development prices |
| 3. Loop and agents | Alex | The three agents (`docs/architecture.md`): the planner and the critic on the battery's actions, and the chat agent's tools; what the agent is shown, the gate, traces, scores and cost per run: `hack/agent.py`, `hack/tools.py`, `hack/catalogue.py`, `hack/store.py`, `hack/tracing.py`, `sql/proposals.sql`. LibreChat and the MCP server: `hack/server.py`, `config/librechat.yaml`. Merging, and the contracts below | One traced run that proposes an action on German prices, with the critic's verdict |
| 4. Screen (UX) | Ziad | The approval console: pending proposals, the uncertainty band, the critic's verdict (`agree` or `concern`, with its note), approve or reject. A new `hack/console.py`. It calls `store.decide` and `store.execute` as `hack/decide.py` does, on a loopback port of its own, and is not a tool on the MCP server | The console showing a made-up pending proposal |
| 5. Pitch and submission | Vasiliki | Registration, `README.md`, the demo script, the video and the slide of misses; the Langfuse cloud project and its link for the judges; published sources for the battery's assumed figures | Team registered; an outline of the pitch |

**The demo** has two surfaces. LibreChat is where a person asks open questions and gets forecasts and proposals;
the console is where a person approves or rejects. The terminal approval stays as the thing that works first.

**If we are behind**, the chat's restyle is cut first, then weather. The German backtest table and
one traced, approved proposal are kept at all costs.

**Contracts between the verticals**, kept by vertical 3:

- **Series:** `PRICE_DE_LU` in `hack.points`, one price every 15 minutes, UTC.
- **Forecast rows:** `forecast_steps` (`sql/forecast_steps.sql`), one row per series and step with the median,
  q10, q90, q01, q99 and the model, filled only for series whose name starts with `PRICE_`.
- **Actions:** the `[[action]]` entries in `config/battery.toml`. The gate takes one action id from that list.
- **Three agents**, all `mistral-large-4`, named as in `docs/architecture.md`: the **planner** (`proposer` in the
  code and the trace) and the **critic** (the loop's risk checker), one after the other in a run of `hack.agent`;
  and the **chat agent**, in LibreChat, with our tools over MCP. None can approve, reject or execute.
- **What the planner is shown:** for each action, the euros it is forecast to earn in a median, a low and a high
  case, and the cheapest and the dearest stretch of the day. It proposes one action.
- **The critic** reviews each proposal of a `hack.agent` run: `agree` or `concern`, with a note. A concern is
  raised for a proposal that loses money in the bad case: charging at the high end of the band and selling at the
  low end. The verdict shows beside the proposal and never blocks it. The chat agent's proposals get no review.
  Nothing acts by itself.

**Already here, not to be built again:** the quantile forecast from SQL and its cache, the `proposals`,
`decisions` and `action_log` tables, traces and scores, the critic agent and cost per run, the price loaders and
the battery's model.

## What a worktree shares

Every worktree on one laptop uses the same two Docker stacks, the same ClickHouse and Langfuse, and the primary
checkout's `.env` and `vendor/`. Its own: the code, `.venv` (made by the first `uv run`), the forecast cache, and
a scratch database for each test run.

- `./scripts/up.sh` and `./scripts/down.sh` run from the primary checkout only, and refuse anywhere else.
  `./scripts/check.sh` runs anywhere. To try a change to `compose/` or `config/` before it merges, a person
  switches the primary checkout to the branch.
- The `hack` database holds the proposals a person decides from. To run the agent or the MCP server from a
  worktree without adding to them, set `HACK_DB=hack_<task>`, and `HACK_MCP_PORT` for a second server. The
  series are always read from `hack`.
- `GUARD_ALLOW_MAIN=1` in the environment an agent starts from lets it edit in a checkout that is on `main`.
  It is for the time before the fan-out. A person sets it, never an agent.

## Commands

```
./scripts/up.sh                      # both stacks; export MISTRAL_API_KEY first, or LibreChat has no key
./scripts/up.sh --build              # the same, building the forecast images again: needs the network
./scripts/check.sh                   # stacks up, loopback only, vendor/ unmodified
uv run pytest                        # about 6 s; needs ClickHouse on 127.0.0.1:8125
python3 -I scripts/guard.py --all    # the guard over every tracked file, as CI runs it
uv run python -m hack.server         # the MCP server on 127.0.0.1:8765; restart LibreChat after starting it
uv run python -m hack.agent          # one run on PRICE_DE_LU, planner then critic (a few cents of Mistral)
uv run python -m hack.decide         # a person's: list, show, approve or reject
uv run python -m hack.backtest --held-back --first-run    # Friday's table again, no Mistral call
```

CI (`.github/workflows/ci.yml`) runs the guard and the tests against a plain ClickHouse: no model service, no
series, no Mistral, no Langfuse. A test that needs the loaded series skips there.

## Layout

| Path | What |
| --- | --- |
| `hack/` | The loop: `price_forecast` (one forecast per delivery day), `battery` (five actions and what each earns), `agent` (the planner and the critic), `tools` and `server` (what a model can call), `store` (proposals and the gate, in SQL), `decide` (the person's path), `tracing`, and `backtest_prices` beside the loop. `forecast`, `backtest` and `policies` are the Rhine's |
| `config/` | `battery.toml` (the battery and its five actions), `actions.toml` (the planner's task text), `prices.toml` (Mistral's price per token, for the cost per run), `librechat.yaml`. `costs.toml` and the `[[action]]` entries of `actions.toml` are the Rhine's |
| `sql/` | Tables for the series and the proposals; the forecast query |
| `compose/` | `stack.override.yml`: loopback ports and LibreChat's wiring, laid over the upstream stack. `librechat-brand/`: the chat's image, LibreChat's own plus `brand/` and one stylesheet, `chat.css` |
| `scripts/` | `up.sh`, `down.sh`, `check.sh`, `pull_prices.py` and `load_prices.py`, `guard.py`. The gauge and Texas scripts are from earlier ideas |
| `tests/` | Run against the real ClickHouse, in a scratch database |
| `data/` | The Rhine's gauge readings and kept answers, from earlier work. `data/history/` (the prices too) and `data/cache/forecast/` are not in git |
| `docs/` | `architecture.md`, `handback.md`, `timings.md`, `prep-log.md`, `decisions/` |
| `brand/` | The one look (seam 6): `tokens.css`, the font, the logo, and `preview.html` with the shared elements. Before any page, chart, chat style or slide, read `.claude/skills/brand-ui/SKILL.md`, whatever agent you are |
| `vendor/` | The two upstream repos, cloned by `scripts/bootstrap.sh`. Not in git, never edited |
| `PREREG.md` | The backtest's pre-registration. In force |

<!-- teamroom:start -->
## Parallel agents (teamroom)

Other agents may be working in this repo at the same time, in other worktrees or on teammates' machines. The `teamroom` MCP server shows what they are changing.

- When you start a task, call `teamroom_post_note` with your plan and the files you expect to change.
- Before editing a file, call `teamroom_check_overlap` with it. If another session is changing it:
  - Same lines or same behaviour (the same function's logic, a rename, a changed signature): stop, tell the user who is in the file and what they plan, and ask whether to wait, coordinate or continue.
  - A different part of the file: tell the user in one line, keep their change intact, and continue.
  - Not sure which: ask the user.
- After you change a file someone else is in, post a note with `teamroom_post_note` saying what you changed, so they see it before they merge.
- If a teamroom tool result starts with "Heads up", read it: another session just started changing a file you are working on.
- Without MCP, the same works from the shell: `teamroom note "<plan>" --files a.ts,b.ts` and `teamroom check <files>`.
<!-- teamroom:end -->
