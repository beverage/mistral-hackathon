# Vertical 2: product and evaluation (Samien)

**Goal.** One table of euros: what the battery would have earned under four policies (naive, forecast only, agent,
perfect hindsight), with the days the agent got wrong listed by date.

**Done when** `uv run python -m hack.backtest_prices` prints that table for the development days, and the same
command with `--held-back` prints it once for the held-back days after the pre-registration is in force.

## Start from

- `config/battery.toml`: 10 MWh, 5 MW, 90% round trip, one cycle a day, and five actions (`hold` and four pairs
  of windows). The list was chosen on French prices and says "Paris time".
- `hack/battery.py`, on `main` with tests: `load()`, `check(model)`, `window(day, opens, battery)`,
  `value(model, action_id, day, prices)`, `values(model, day, prices)`, `best_action(model, day, prices)`,
  `best_free_plan(model, day, prices)`. `prices` is a dict or pairs of UTC time to EUR/MWh.
- `hack/backtest.py` and `hack/policies.py` are the Rhine backtest. Read them for the shape (kept answers on disk,
  a database of its own for the agent's proposals, a table with misses). Do not edit them.
- `PREREG-PRICES.md`, a draft on pull request 8: section 6 defines every row of your table.

## You give

Seam 2 in `README.md`: `battery.forecast_values(model, day, steps)`. Seam 5: `docs/backtest-prices-dev.txt`. And
to Alex, for section 9 of the pre-registration: the naive action's id and what the check of the list found.

## Files

Yours: `config/battery.toml`, `hack/battery.py`, `tests/test_battery.py`, `hack/backtest_prices.py` (new),
`tests/test_backtest_prices.py` (new), `data/backtest-prices/` (the agent's kept answers). Not yours:
`hack/backtest.py`, `hack/policies.py`, `hack/agent.py`, `hack/price_forecast.py`.

## Steps

1. **Naive and perfect hindsight on German development prices.** For every delivery day from 1 October 2025 to
   15 October 2026: `values()` on `PRICE_DE_LU`. Print the total for each action taken every day, the total for
   `best_action`, and the total for `best_free_plan` (the ceiling). The naive action is the one with the highest
   total. *Check:* a test on three made-up days with a known answer; the run itself on the loaded series.
2. **`forecast_values(model, day, steps)`**, the signature in seam 2. *Check:* a test where the median earns, the
   low case loses and the high case earns more, and `hold` is 0 in all three. Open the pull request here:
   vertical 3 is waiting for this one.
3. **Germany in `config/battery.toml`.** `zone = "Europe/Berlin"` and "Berlin time" in the descriptions (the same
   clock as Paris, so no figure moves). Then the check the pre-registration asks for: on German development
   prices, what share of the ceiling does the list reach? The French figure was 93.7%. Change a window only if
   the German share is clearly worse, and say which in the pull request. After this the list is frozen.
4. **The forecast-only row.** For each day, the action with the highest `median` from `forecast_values`, scored
   on the prices the day had. Forecasts from `price_forecast.steps_for(day)`, or `forecast.fetch_forecast` until
   that is on `main`. Start with the 60 days vertical 1 forecasts first.
5. **The agent's row.** One `run_agent` per day at effort `low`, tagged `backtest`, inside a database of its own
   (as `policies.own_database()` does), answers kept in `data/backtest-prices/` so that printing again calls
   nothing. A run without a valid proposal is scored as `hold` and counted. **Ask Alex before the first full run:**
   60 days is 60 agent runs, and a run's cost in dollars is in its result (`cost_usd`).
6. **The report.** Euros per policy; achievable gain (hindsight minus naive); captured (agent minus naive); the
   share; the misses, each with its date and cost; how many proposals the checker flagged and what those earned
   against `hold`. Save as `docs/backtest-prices-dev.txt`.
7. **The held-back run, once**, when the pre-registration is in force and vertical 1 has loaded the prices:
   `--held-back`, into `docs/backtest-prices-held-back.txt`. 3 and 4 December are reported by name whatever
   happened on them.

## Defaults

- Ties go to the first action in the file, and `hold` is first.
- The naive action is fixed from development days and never recomputed on held-back ones.
- While `PREREG-PRICES.md` reads `Status: draft`, your session may fill the open rows of its section 9 with what
  it measured. The status line is Alex's. Once it is in force no agent edits the file.

## Traps

- Development totals are a check of the harness, not a result: the list and the naive action were chosen on them.
- A day is a local day. `battery.window()` already handles the clock changes: use it, never a fixed offset.
- No rerun of an agent's day to get a better answer. A run that failed on a Mistral error is not an answer and is
  made again; anything else stands.
- The teammate's "three plans" (naive, optimised, one in between) map onto the policies here: naive, perfect
  hindsight, and forecast only or agent. Say "policy", as `GLOSSARY.md` does.
