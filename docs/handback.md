# Hand-back, Friday 4 December 2026

What `HANDOFF.md`, section 9, asks for. Written at 14:55, after milestones M0 to M6.

**The loop runs on this laptop, end to end, once.** A series in ClickHouse, a Timestral forecast from SQL, Mistral
Large 4 proposing one action, a pending proposal, a person's decision in a terminal, a dry run recorded, a trace
in Langfuse. LibreChat is the demo surface. The backtest ran once on the held-back period under a committed
pre-registration.

**Every step has now been done once with a person in it.** At 15:52 Alex approved `p-55de096f`, the proposal
his LibreChat chat had filed, in a terminal. The decision, the dry run and the `human_decision` score on the
trace were then read back from ClickHouse and Langfuse. Four test proposals are still pending. The traces have
been read through Langfuse's API only; nobody has recorded looking at one in the Langfuse UI.

**Since 16:48 the repo has the process of the last hackathon**: a guard, agent hooks, a pre-commit hook, CI,
a decisions folder and `AGENTS.md`. From the fan-out on Saturday, changes go through a worktree and a pull
request, merged on green CI with no review. Until then they are pushed straight to `main` (Alex, 16:58). The
README's "Changing the repo" lists the pieces and what was tried.

## 1. Timings

All of them are in `docs/timings.md`. The ones that shape Saturday:

| What | Time |
| --- | --- |
| `./scripts/up.sh`, images cached, empty volumes | 68 to 84 s |
| `./scripts/up.sh` from stopped stacks, data kept (Friday 21:53) | 83 s, with a 235 MB download nobody asked for |
| `./scripts/up.sh` with only the forecast stack stopped, no build (Saturday 00:32) | 14 s; the forecast stack 11 s, against 54 s |
| The whole morning order, from `down.sh` to `check.sh` passing | 2 min 22 s |
| `./scripts/up.sh`, first time on a machine | 4 min 15 s; upstream warns of 20 min |
| One forecast from SQL, 4,096 readings of history, 64 hours ahead | 0.5 to 0.6 s |
| One agent run from `hack/agent.py`, low effort, with the cost table | 12 s median, 24 s longest |
| One chat answer in LibreChat, at high effort (it is set to low since, not measured again) | 32 s |
| Recreating the LibreChat container | 19 s |
| The held-back backtest, 185 forecasts and 47 agent runs | 11 min 50 s |
| The same table again, from the kept answers | 2 s |
| `uv run pytest`, 44 tests | 6 s |
| CI on GitHub, one run: the guard and the tests | 50 s |

Mistral Large 4 today: 164 calls. The held-back run was 95 of them, 134,360 tokens in and 45,487 out.

## 2. What broke, and how it was fixed

| Milestone | What broke | Fix |
| --- | --- | --- |
| M0 | Ports 3000, 8000 and 9090 were held by another project | That project was stopped. Check for port holders before `up.sh` on any machine |
| M0 | Docker had 7.7 GiB; the new limit did not apply on "Apply & restart" | Quit Docker Desktop and start it again. It now has 15.6 GiB |
| M0 | Four services published on all interfaces, not the two the handoff names | `compose/stack.override.yml` rebinds all four, with `ports: !override` |
| M0 | An `OPENAI_API_KEY` in the shell went into the stack's `rag_api` container | `scripts/lib.sh` unsets every name the stack's `.env` defines |
| M0 | The forecast repo serves TimesFM by default (non-commercial weights) | `scripts/lib.sh` always sets Timestral and refuses anything else |
| Data | The API keeps 31 days; 16 October to 1 November was already gone | The station's history download has 15-minute readings since 2000 |
| Data | The API and the history differ by 1 to 2 cm at some gauges | One source per series: the history. Kaub is identical in both |
| M1 | The model service refuses more than 8,192 readings or 256 steps | Stay inside: 4,096 readings, 256 steps, which is 64 hours |
| M2 | 9 of 15 first proposals were rejected: the last reading cited as a forecast | An `observed` label in the schema. Then 0 of 15 |
| M2 | The same input gave different actions on different runs | One kept answer per decision time; a run is one sample |
| M3 | Examples on the web are for version 1 of the MCP library; `FastMCP` is gone | `MCPServer`, with host and port passed to `run()` |
| M3 | A SQL alias hid the column of the same name; `get_forecast` failed for a real client | Fixed, and a test on the real series covers it |
| M3 | "Latest decision is approved" is true for a proposal with no decision at all | The gate counts rows: one approval, no rejection, no earlier run |
| M4 | This Langfuse answers 404 on the old read endpoints | `/api/public/v2/observations` and `/api/public/v3/scores` |
| M4 | Adding an event to a finished trace gave the trace a second root | The person's decision is a score on the trace |
| M5 | The carrier's site refuses automated reading (HTTP 403) | The surcharge table was read in a browser and confirmed by Alex |
| M5 | A failed call to Mistral could have been kept as the agent's answer | Such a run stops the backtest and nothing is stored |
| M5 | Backtest proposals would have filled the list a person decides from | They go to a database of their own, `hack_backtest` |
| M6 | The MCP library refused the LibreChat container's requests (HTTP 421) | The server allows the name `host.docker.internal` on its own port |
| Process | GitHub refuses a rule for `main`, and auto-merge, on a private repo on the free plan | Not fixed. The hooks and agreement hold it until the plan or the visibility changes |
| Process | `up.sh` from a worktree would have started a second copy of both stacks | `up.sh`, `down.sh`, `bootstrap.sh` and `make_env.sh` refuse outside the primary checkout |
| Process | Every test run used the one scratch database `hack_test` | Each run has its own, `hack_test_<pid>` |
| Cold start | `up.sh` rebuilt ClickHouse on a newer upstream patch, 26.8.54.12 to 26.8.55.16, unasked | Since Saturday 00:30 `up.sh` builds only a missing image, or with `--build`. The held-back table is the same on 26.8.55.16 |

**Broken and not fixed:**

- **The first word of each piece of a chat answer is missing in LibreChat.** Mistral sends the end of its
  reasoning and the start of its answer in one streamed delta, and LibreChat drops it. The reasoning cannot be
  switched off. Two things are left to try: LibreChat's "disable streaming" switch, or a small pass-through that
  mends that delta.
- **The chat's model does not see the cost table**, so the chat is not the agent the backtest measured.
- **The chat's reasoning effort was high in the one tested chat.** It is set to low since 15:41, as the measured
  agent uses. No chat has been sent since, so its effect is not measured.

**Not broken, but a result to state plainly:**

- At 48 hours Timestral does not beat "tomorrow equals today" by the rule written down beforehand.
- The agent captured 4% of the achievable gain.
- The held-back period is used up for Kaub. Anything tuned from here on is not tested on unseen data.

## 3. What is left for Saturday, in order

**Before 10:30**

1. **Do not pull images.** Six of the stack's images have floating tags (`docs/timings.md`, M0).
   - **`up.sh` no longer pulls one by itself.** Until Saturday 00:30 it built the forecast images on every
     start, and a build looks up `clickhouse/clickhouse-server:26.8` at the registry: on Friday at 21:53 that
     brought a newer patch and a 235 MB download. Now it builds only an image that is missing (Alex's word,
     Saturday 00:27). So no `--build` on the day unless the newer base is wanted, and the two
     `clickhouse-timeseries-ai-*` images stay on the machine.
   - The state to expect: ClickHouse 26.8.55.16, which `up.sh` now prints, every row and every other image as
     on Friday.
   - Still not tried: a start with the network off. The build was the start's one known look-up at a registry.
     Whether anything else in the two stacks reaches out when it starts is not known.
2. (Tried from stopped stacks on Friday at 21:53: it works as written, 2 min 22 s in all.)
   Start Docker, then in a shell that has `MISTRAL_API_KEY`, in this order: `./scripts/up.sh`;
   `uv run python -m hack.server` in a terminal of its own; `docker restart agentic-data-stack-librechat-1`;
   `./scripts/check.sh`. The MCP server needs the forecast stack, which stays down after a Docker restart
   until `up.sh` runs, and LibreChat connects to the MCP server only when it starts.
   - **Every `up.sh` needs the key, not only the first.** On Saturday at 08:46 one from a shell without it
     recreated a working LibreChat with no key. `check.sh` says so, and `up.sh` again with the key mends it.
     To put the key in a shell without it landing in the shell's history:
     `read -s MISTRAL_API_KEY && export MISTRAL_API_KEY`, then paste it and press Enter.
3. Pull the gauge readings: `uv run python -I scripts/pull_pegel.py`. This only saves files.
4. If anything is committed before 10:30, move the tag and push both: `git tag -f pre-event`, `git push`,
   `git push -f origin pre-event`. The repo is on GitHub, private (`beverage/mistral-hackathon`), since
   Friday 16:08. VassoD was invited on Saturday at 08:49 and has accepted. SierraHotel75, cyZ-tech2 and
   Plouplou37 were invited at 09:48 and had not yet accepted then. All have write access. Each follows "From a
   fresh clone" in the README, with a Mistral key of their own.
   - **An agent session is now refused edits in a checkout on `main`.** Until the fan-out it edits in a
     worktree and `main` is fast-forwarded to its branch, with no pull request; or a person sets
     `GUARD_ALLOW_MAIN=1` in the agent's environment. From the fan-out it opens a pull request (`AGENTS.md`).
   - **Decide how `main` is held once the team fans out.** GitHub refuses the rule in
     `.github/rulesets/main.json` on a private repo on the free plan. Three ways, Alex's choice: leave it to
     the hooks and to agreement; GitHub Pro; or make the repo public once the hosts have answered on prior
     work. With either of the last two, the README's "Changing the repo" has the command that turns it on.
   - CI on a private repo uses the account's Actions minutes. A public repo's runs are free.
   - Set the cutoffs for the day: `AGENTS.md` has a line waiting for them.

**At the opening**

5. **Answered on Saturday at 10:33: prior work is allowed, and so is our own data.** When asked, say what was
   brought: `docs/prep-log.md` lists it with dates, and the tag `pre-event` (`ad1f15b`) marks the line. The
   other open questions are in `HANDOFF.md`, section 8.

**Then, if the idea stays the Rhine at Kaub**

6. **Decide whether to load Saturday's readings.** A chat forecasts from the newest reading in the database, now
   3 December 22:30. Loading newer ones (`pull_pegel_history.py --accept-terms`, then
   `load_series.py --held-back KAUB_W`) moves "now" forward. `PREREG.md` says a newer download extends the
   held-back period, so `hack.backtest --held-back` then covers the added days, and `--agent` asks the agent for
   the new mornings. `hack.backtest --held-back --first-run` prints Friday's table again whatever is loaded.
   Loading a newer download was not tried.
7. **Give the chat the task text and the cost table**, through a saved LibreChat agent or the MCP server's
   instructions, so that the chat is the measured agent.
8. **Work on the 4%.** The forecast missed two fast rises, and the agent followed the median. Leads: the
   upstream gauges (Maxau, Worms, Mainz are loaded up to 15 October) as inputs, and a task text that weighs the
   quantiles against the costs. Develop on readings up to 15 October only.
9. **A new unseen test needs new data**: readings after 3 December, or another gauge, with its own
   pre-registration written first.
10. Mend the missing first word, if it matters for the demo.

**For the demo**

11. **The approval** is `uv run python -m hack.decide` to list the pending proposals, the same with an id to
    show one, and with `approve` or `reject` after the id to decide. It was done once on Friday, on
    `p-55de096f`. Still to do before the demo: open that trace in the Langfuse UI and see how the
    `human_decision` score looks there. Showing a proposal prints every figure it cites, 41 lines for a chat's
    proposal, so it scrolls.
12. **A console for the approvals** (Alex, 4 December: wanted, and it is event work, so nothing of it exists).
    A page that lists the pending proposals and lets a person approve or reject. What is already there to
    build it on: `hack/store.py` lists, decides and runs the gate (`pending`, `decide`, `execute`), and
    `hack/decide.py` is 81 lines that call it. Three things to keep:
    - It must not be reachable as a tool. Keep it out of the MCP server, on a port of its own, loopback only.
    - A button is weaker than the terminal check: anything on this laptop that can send a web request could
      press it, including a model that has a tool for fetching pages or running code. Give the page a secret
      that only the person's browser holds.
    - The gate stays where it is, in the SQL of `store.execute`. The page calls `store.decide` and then
      `store.execute`, as `hack/decide.py` does, and gets no other way into the action log.
13. Say on stage that an approved action lands in a table and a readable message, and nothing else happens.

## 4. Five lines for Alex's notes

1. The loop runs on the laptop: `./scripts/up.sh`, `./scripts/check.sh`; forecast from SQL in 0.5 s, agent run
   in 12 s, one LibreChat answer in 32 s; start `uv run python -m hack.server` before LibreChat.
2. LibreChat is the demo surface: Mistral Large 4 plus our MCP server with three tools, none of which approves;
   approval is `uv run python -m hack.decide` in a terminal, done once on Friday (`p-55de096f`).
3. Backtest, pre-registered, 16 October to 1 December: Timestral beats "tomorrow equals today" at 24 hours
   (8.5 against 11.0 cm) and shows no clear difference at 48 hours (17.2 against 19.8 cm).
4. Decision layer: default 37,290, agent 37,095, hindsight 32,580 euros per 40' container; the agent captured 4%
   of the achievable gain with no false alarm; the held-back period is used up for Kaub.
5. Prior work and our own data are allowed (the hosts, Saturday): `pre-event` marks what was brought and
   `docs/prep-log.md` lists it; known flaws: the chat lacks the cost table and drops the first word of answers;
   do not pull images at the venue.

## 5. Saturday, vertical 1: data and forecast (Quentin, 13:40)

**Done, on `main`.** `hack/price_forecast.py` gives seam 1: `asof_for(day)` and `steps_for(day, series, arm)`,
one forecast per delivery day in `hack.forecast_steps` (#13). The error table of `PREREG-PRICES.md` section 5
is in SQL (#18). On 60 development days (17 August to 15 October 2026, `PRICE_DE_LU`), Timestral's median beats
both baselines: 29.4 EUR/MWh against 43.1 for the same quarter-hour yesterday and 53.6 for a week before. Its
q10-q90 band holds 69% of the prices, not 80% (`docs/forecast-prices-dev.txt`, #24).

**The ClickHouse Cloud service has no `aiForecast`.** It holds the development prices of both zones and the
337 days of forecasts that Sami made on a laptop with `scripts/local_timestral.py`, stored as
`timestral-209m-local`. Cloud cannot make a new forecast. `get_forecast` and every model call fail there; only
stored days can be read. Port 8443 is blocked on the venue's network, so Cloud is reached on 443.

**Left, in order:**
1. The year from 13 November 2025: everything is stored, about 5 minutes, no model call.
2. The held-back days, once `PREREG-PRICES.md` is in force. Their forecasts must also be made locally.
3. Weather, as arm `with_weather`: series `WX_…` not downloaded yet.
4. France, layer 1 only, if there is time: no local forecasts for it yet.
