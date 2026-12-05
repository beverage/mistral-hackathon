# Kick-off specs, one per vertical

`AGENTS.md` says who owns what. These pages say what to build first, against which signatures, and how to know it
is done, so that an owner's agent can start without asking. One page each, same headings.

| Page | Owner | First deliverable |
| --- | --- | --- |
| `1-data-and-forecast.md` | Quentin | A stored forecast on `PRICE_DE_LU`, with its error on development days |
| `2-product-and-evaluation.md` | Sami | Naive and perfect-hindsight euros on German development prices |
| `3-loop-and-agents.md` | Alex | One traced run that proposes an action on German prices, with the checker's flag |
| `4-screen.md` | Ziad | The console showing a made-up pending proposal |
| `5-pitch-and-submission.md` | Vasiliki | Team registered; an outline of the pitch |

**To start:** tell your agent "You are in vertical N. Read `AGENTS.md`, `GLOSSARY.md` and
`docs/spec/verticals/N-….md`, then begin at step 1." It makes its own worktree (rule 2) and posts a teamroom note.

Written Saturday 5 December 2026, 12:17, by Claude at Alex's request, from the code on `main` at `d2f8dd4`. Where a
page says **default**, nobody decided it: it is the choice that lets work start, and the owner may change it. A
change to a seam below is not the owner's alone: tell vertical 3 first. Seam 6 and the chat's stretch steps were
added at 12:33, on Alex's word. At 12:37 the look became vertical 5's to give: Alex's correction.

## The seams

Every vertical codes against these from the first minute. The names are fixed here so that nobody waits.

**1. Forecast rows (vertical 1 gives; 2, 3 and 4 take).** One forecast per delivery day D and series, in
`hack.forecast_steps` (`sql/forecast_steps.sql`), always in the database `hack`, like the series, whatever
`HACK_DB` says.

- `arm` is `prices_only`. A forecast that is also given weather is `with_weather`.
- `asof` is the UTC time of the last price of D-1 (23:45 in Europe/Berlin). `step` runs from 1, `ts` is
  `asof + step * 900 s`, and there are as many steps as D has quarter-hours: 96, or 92 or 100 when the clocks change.
- Read through `hack/price_forecast.py`, never with SQL of your own:

```python
def asof_for(day: date) -> datetime:
    """UTC, no zone: the last quarter-hour of the day before `day` in Europe/Berlin."""

def steps_for(day: date, series: str = "PRICE_DE_LU", arm: str = "prices_only") -> list[dict]:
    """[{"step", "ts", "median", "q10", "q90", "q01", "q99"}] for delivery day `day`; ts is a UTC datetime
    without a zone. Makes and stores the forecast if it is not there yet."""
```

Until that file is on `main`: `hack.forecast.fetch_forecast("PRICE_DE_LU", asof, horizon=96)` returns the same
columns from the same model today (cached on disk; `ts` comes back as text).

**2. Forecast euros per action (vertical 2 gives; 3 takes).** In `hack/battery.py`:

```python
def forecast_values(model: dict, day: date, steps: list[dict]) -> dict[str, dict[str, float]]:
    """Action id -> {"median", "low", "high"} in euros, in file order.
    median: value() on the medians. low: the charge window priced at q90 and the discharge window at q10.
    high: the other way round. hold is 0 in all three."""
```

**3. What is stored with a proposal (vertical 3 gives; 4 takes).** `store.get_proposal(id)` as today, with:

```
forecast  = store.get_forecast(proposal["forecast_id"])["shown"]
forecast["day"]      "2026-10-15"                      the delivery day, local
forecast["series"]   "PRICE_DE_LU"
forecast["actions"]  [{"id", "description", "median", "low", "high"}, ...]     euros, the whole list
forecast["steps"]    [{"ts", "median", "q10", "q90"}, ...]                     every quarter-hour of the day, UTC
proposal["figures"]  [{"action_id", "case", "value"}, ...]    case is median, low or high; each one is in actions
proposal["review"]   {"reviewer": "risk_checker", "verdict": "agree" | "concern", "note"}   or None
```

`verdict == "concern"` is the flag. It is shown and blocks nothing.

**4. The gate (vertical 3 gives; 4 takes).** The console calls `store.pending()`, `store.get_proposal(id)`,
`store.decide(id, "approved" | "rejected", decided_by, note)`, then `store.execute(id)` after an approval, then
`tracing.record_decision(proposal)`: the same five calls as `hack/decide.py`, and no SQL of its own.

**5. The tables for the pitch (verticals 1 and 2 give; 5 takes).** Printed tables are committed as text:
`docs/forecast-prices-dev.txt`, `docs/backtest-prices-dev.txt`, and after the held-back run
`docs/forecast-prices-held-back.txt` and `docs/backtest-prices-held-back.txt`. A number in the pitch, the README or
the video is copied from one of these files or it is not said.

**6. The look (vertical 5 gives; 3 and 4 take).** One folder, `brand/`, so that the console, the chat and the deck
look like one product. `brand/tokens.css` holds these variables on `:root` and nothing else. The names are fixed
here; the values are Vasiliki's, who chooses the brand for the deck first and gives it to Ziad for the console.

| Variable | For |
| --- | --- |
| `--brand-bg`, `--brand-surface` | The page, and what sits on it: cards, panels, the chat's messages |
| `--brand-text`, `--brand-muted` | Text, and secondary text |
| `--brand-border` | Lines and outlines |
| `--brand-accent` | Buttons, links, the median line |
| `--brand-band` | The q10 to q90 band |
| `--brand-good`, `--brand-warn`, `--brand-bad` | Earns, flagged, loses |
| `--brand-font` | One family, whose files are in `brand/fonts/` |
| `--brand-radius` | Corners |

Beside it: `brand/logo.svg`, and the font as files in `brand/fonts/`, under a licence that lets us keep them in
the repository. One theme, light or dark, not both. The console uses the file as it is, the chat's stylesheet
sets LibreChat's own variables from it, and the deck is where the values were chosen.

## Who waits for whom

| Vertical | Can start now | Waits for | Uses until then |
| --- | --- | --- | --- |
| 1 | Everything | Nobody | |
| 2 | Steps 1 to 3 | Vertical 3's `run_agent` for the agent's row | `fetch_forecast` for the forecast-only row |
| 3 | Steps 1 and 2 | Vertical 2's `forecast_values` | A fake with the signature above, in the tests |
| 4 | Everything | Vertical 3's first real proposal | A made-up one, written with seam 3's shape in a database of its own |
| 5 | Everything | The tables of seam 5 | Placeholders marked `TODO`, never a guessed number |

The chat's restyle (vertical 3's stretch steps) waits for `brand/` to be on `main`. The console does not wait: it
declares the same variable names with placeholder values until then.

## The order of the day

1. **Development days only**, for everyone: delivery days up to 15 October 2026. That is all `hack.points` holds
   (36,480 prices per zone, to 15 October 21:45 UTC). The day to try things on is **15 October 2026**.
2. **Alex puts `PREREG-PRICES.md` in force** once the naive action is named, the action list is checked on German
   prices and the prompt is committed. It is a draft, on pull request 8, until then.
3. **The held-back run, once**: vertical 1 loads with `--held-back` and prints its table, vertical 2 prints its.
4. **The demo** runs on a held-back day only after step 3. 3 December is the day to show.

## For every session

- A worktree of your own, a sibling folder: `git worktree add ../mistral-hackathon-<task> -b <task>`. One pull
  request per step that works, small, merged on green CI by Alex's word.
- `HACK_DB=hack_<task>` whenever you run the agent, the MCP server or the console, so the `hack` database keeps
  only proposals a person should decide.
- `uv run pytest` before saying done. A test that needs the series or the model service skips in CI: say which
  ran and which did not.
- No agent approves or rejects a proposal in `hack`, clicks approve in the console, or runs `hack/decide.py`.
- Stuck for more than ten minutes on someone else's seam: post a teamroom note naming the seam, and go on with
  the fake.
