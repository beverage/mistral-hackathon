# Vertical 3: loop and agents (Alex)

**Goal.** One command makes a traced proposal for the battery on a German delivery day: a planner picks one action
from the list, a risk checker flags it or not, and it waits for a person. The same tools answer in LibreChat.

**Done when** `HACK_DB=hack_loop uv run python -m hack.agent --series PRICE_DE_LU --day 2026-10-15` stores one
pending proposal with a review, and its trace in Langfuse shows the forecast span, both agents, the scores and
the cost. (`--day` is new: today the command takes `--asof`.)

## Start from

- `hack/agent.py`: `run_agent(client, series, asof, effort=None, tags=(), critic=False)` returns the proposal id,
  the critic's review and `cost_usd`. `review(client, proposal_id)` is the critic: one Mistral call, no tools.
- `hack/tools.py`: `get_forecast`, `propose_action`, `get_proposal`, each traced. `figure_problems()` refuses a
  figure the model was not shown.
- `hack/store.py`: `save_forecast`, `propose`, `review`, `pending`, `decide`, `execute`. The gate is SQL.
- `hack/catalogue.py` reads the Rhine's `config/actions.toml`. Four callers use `catalogue.actions()`:
  `store.execute`, `tools.propose_action`, `agent.py` (prompt and tool schema) and `server.py`.
- Everything above is still wired to the Rhine: a forecast row every 6 hours, a cost table for low water.

## You give

Seams 3 and 4 in `README.md`: the shape of what is stored with a proposal, and the gate's five calls. To vertical
2: `run_agent` working on a delivery day. To vertical 5: a trace worth showing.

## Files

Yours: `hack/agent.py`, `hack/tools.py`, `hack/catalogue.py`, `hack/store.py`, `hack/tracing.py`,
`hack/server.py`, `sql/proposals.sql`, `config/actions.toml`, `config/librechat.yaml`, `tests/test_gate.py`, a
new `tests/test_loop_prices.py`, and for the stretch steps `compose/stack.override.yml` and a new
`compose/librechat-brand/`. Not yours: `brand/`, `hack/battery.py`, `config/battery.toml`, `hack/price_forecast.py`,
`hack/console.py`, `hack/decide.py` beyond what `show()` needs to print the new figures.

## Steps

1. **The catalogue is the battery's list.** `catalogue.actions()` returns id to description from the `[[action]]`
   entries of `config/battery.toml`. The gate, the tool schema and the MCP server follow without another change.
   *Check:* `tests/test_gate.py` passes with `hold` and `midday_to_evening`; a Rhine id is refused.
2. **What the planner is shown.** `get_forecast(series, day)` builds seam 3's `shown`: the steps of the day from
   `price_forecast.steps_for` (or `fetch_forecast` until it lands), and for each action its euros in the median,
   low and high case from `battery.forecast_values` (a fake with that signature in the tests until it lands).
   The model sees `actions` and a short summary of the day (the cheapest and dearest two hours of the median);
   `steps` is stored for the console and not sent to the model. *Check:* a test that `shown` has the seam's keys.
3. **What the planner may cite.** `propose_action` takes figures `{"action_id", "case", "value"}` and refuses one
   that is not in `shown["actions"]` to the cent. The task text in `config/actions.toml` becomes the battery's:
   one action for tomorrow, the three cases, `hold` when nothing earns. The Rhine cost table leaves the prompt.
   *Check:* a test with an invented figure is refused; a copied one is stored.
4. **The risk checker.** `review()` is given the proposal and the three cases of its action. The rule decides the
   verdict: `concern` when the low case is below zero, else `agree`. The model writes the note in one or two
   sentences a person can act on. Stored with `reviewer = "risk_checker"`. *Check:* a test of the rule with the
   model call replaced; one real run.
5. **One traced run** on 15 October 2026, in `HACK_DB=hack_loop`. Scores on the trace: `critic_verdict`,
   `forecast_eur` (the median case of the chosen action), `low_case_eur`, and the cost. Open the pull request
   here: verticals 2 and 4 are waiting for this one.
6. **LibreChat.** `hack/server.py` exposes the same tools, with the day defaulting to the next delivery day after
   the newest price. A person asks "what should the battery do tomorrow?" and gets the three cases and a pending
   proposal id. *Check:* a person asks it in LibreChat; say *not run* until someone has.
7. **After the decision.** `tracing.record_decision` already attaches the person's decision to the trace. Once a
   day's prices are known, add the score `realised_eur` (what the action earned) to its trace.

## Stretch: the chat looks like the console

After step 5, and only when `brand/` (Vasiliki's) and the console's first page are on `main`. Cut first if we are
behind. LibreChat here is v0.8.7, pulled as `librechat:latest`; its whole theme is CSS variables (`--surface-*`,
`--text-*`, `--border-*`, a gray scale, the font Inter) in a static build under `/app/client/dist`.

8. **The chat in our words**, by configuration alone. `APP_TITLE` and `CUSTOM_FOOTER` in the compose override.
   In `config/librechat.yaml`: `interface.customWelcome`; one `modelSpecs` entry, "Battery planner", pinned to
   `mistral-large-4` and the `hack` MCP server; the endpoints we do not use (OpenAI, Anthropic, Google) and the
   menus nobody needs in the demo taken out. These option names are from memory of LibreChat's documentation:
   check each against the documentation for this version before relying on it. *Check:* `./scripts/check.sh`;
   and a person sees our title and one entry in a fresh browser profile, *not run* until someone has.
9. **The chat in our look.** `compose/librechat-brand/`: a Dockerfile that starts `FROM` the official image
   pinned by digest, copies `brand/` in, and adds one stylesheet that sets LibreChat's variables from
   `brand/tokens.css`, for its light and its dark theme alike, with our logo and favicon in place of its own.
   The compose override builds that image in place of `librechat:latest`. The build context is the repository
   root, so that it can reach `brand/`. *Check:* `./scripts/check.sh`; a person compares the chat and the console
   side by side in a fresh browser profile; taking the override's lines out gives the stock chat back.

## Defaults

- The two tool names stay (`get_forecast`, `propose_action`), so tracing, the MCP server and LibreChat's config
  keep working. The `horizon_hours` argument goes; the day comes in.
- `catalogue.task()` keeps reading `config/actions.toml`. Its Rhine `[[action]]` entries stay for
  `catalogue.wait_days()`, which only the Rhine backtest uses.
- The planner runs at the model's default effort in the demo and at `low` in the backtest, as pre-registered.

## Traps

- `store.execute` writes the action's description into the dry-run message: after step 1 it must find the
  battery's, or every approval reads "action no longer in the catalogue".
- The prompt, the tool descriptions and the checker's rule are frozen when `PREREG-PRICES.md` goes in force.
  Anything tuned after that on a held-back day breaks the backtest.
- The server's clock: `HACK_ASOF` pins it. Before the held-back prices are loaded, "tomorrow" is 16 October: it
  can be forecast, but there is no price to score it against.
- `config/` is touched here: run `./scripts/check.sh` as well as the tests.
- The restyle never edits `vendor/` and never rebuilds LibreChat's client from source. A rebuild from source is
  Alex's call, and only for something a stylesheet cannot do.
- Pin the image by digest before step 9: a fresh pull of `latest` in the afternoon would change the build under
  our stylesheet.
- LibreChat registers a service worker that can keep serving the old page. Look at a restyle in a fresh browser
  profile, and run the demo in one.
- No font or stylesheet from a CDN: the venue's network must not be able to change how the demo looks.
