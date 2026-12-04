# Pre-registration of the backtest

Status: in force

What the backtest measures and how, written before anything ran on the held-back period. In force since Friday
4 December 2026, 12:40, when Alex confirmed the band table, the last open item (section 9). The commit that holds
this version also holds the code, the prompt and the cost table the backtest runs with.
`scripts/load_series.py --held-back` refuses to load the held-back readings unless this file reads `in force` and
is committed unchanged.

Drafted Friday 4 December 2026, about 11:15, by Claude. Up to the commit that put it in force, no forecast had been
made from any time after 15 October 2026, and the database held no reading after that day.

## 1. Question

Rule 4 of the event asks for one backtest on data the model has not seen. The hosts have not said whether "the
model" is Timestral or the whole system, so there are two layers:

1. **Forecast.** Does Timestral-209M forecast the series better than a naive baseline?
2. **Decision.** Does the agent's choice of action cost less than always taking the default action, and how much of
   the gain that perfect hindsight would have made does it capture?

## 2. Series

- Rhine water level at Kaub (`KAUB_W`), centimetres above gauge zero, one reading every 15 minutes, unchecked raw
  data from PEGELONLINE.
- One source for the whole series: the history download of 3 December 2026 (`scripts/pull_pegel_history.py`), which
  ends at 3 December 22:30 local time. It is not spliced with the API pull in `data/raw/`.
- Kaub alone. No upstream gauges, no discharge, no covariates.

## 3. Development period and held-back period

| Period | Readings | Used for |
| --- | --- | --- |
| Development | up to 15 October 2026, 23:45 local | Everything that was chosen: prompts, context length, baselines, this file |
| Held back | 16 October 2026 onward | The backtest, once |

- Timestral was released on 15 October 2026, so it cannot have been trained on the held-back readings.
- A forecast made from a time in the held-back period uses every reading up to that time as history, including
  earlier held-back readings. That is how the forecast would have been made on the day.
- A newer download extends the held-back period by the days it adds. Nothing else in this file changes with it.

## 4. Cut-off times

- Every day of the held-back period at 05:00, 11:00, 17:00 and 23:00 local time (Europe/Berlin). 05:00 is when the
  Kaub level is read for the loading day; the other three add forecasts spread over the day.
- A cut-off time is used if the whole 64-hour forecast window after it lies within the data. With the download of
  3 December that is 16 October 05:00 to 1 December 05:00: 185 cut-off times, 47 of them at 05:00.
- None is left out for any other reason. If a reading needed to score a forecast is missing, that one comparison is
  dropped and the table says how many were.

## 5. Layer 1: the forecast

**Forecast under test.** `sql/forecast.sql`: `aiForecast()` in ClickHouse calling Timestral-209M once per cut-off
time, with the 4,096 readings up to and including the cut-off time (42.7 days) as history and 256 steps (64 hours)
ahead. This is the forecast the agent is shown.

**Baselines.** Both use only readings up to the cut-off time.

| Baseline | Forecast for every horizon |
| --- | --- |
| Persistence ("tomorrow equals today") | The last reading |
| Drift | The last reading plus the change over the previous 24 hours, continued at the same rate |

There is no seasonal naive baseline, because the series has no daily cycle: over the last two development years the
mean level by hour of day stays within 0.2 cm of the day's mean, and "same time yesterday" is never better than
persistence. Drift takes its place as the second baseline. On development data it beats persistence up to 36 hours
ahead and loses beyond that.

**Horizons.** 6, 12, 24, 36, 48 and 60 hours after the cut-off time. 24 and 48 hours are the primary ones: from a
05:00 cut-off they are the readings that set the cost of waiting one or two days. (Across the clock change of
25 October those readings are 25 and 49 hours on. Layer 2 uses the 05:00 readings themselves.)

**Metrics, per horizon, over all 185 cut-off times.**

| Metric | Definition |
| --- | --- |
| Mean absolute error | Of Timestral's median, of persistence and of drift, in cm |
| Pinball loss | Mean over the levels 0.1, 0.5 and 0.9. A baseline is one number, so it is scored as that number at every level, which makes its pinball loss half its mean absolute error |
| 80% interval coverage | Share of outcomes between Timestral's 10% and 90% quantiles, bounds included |
| 98% interval coverage | The same for the 1% and 99% quantiles |

**What counts as better.** For each horizon, the difference in mean absolute error between Timestral and
persistence, with a 90% interval from a block bootstrap: whole days are resampled in blocks of 5 consecutive days,
2,000 times, with a fixed seed. Blocks, because forecasts from neighbouring cut-off times miss in the same direction.

- Timestral **beats** persistence at a horizon if the whole interval is below zero.
- It **loses** if the whole interval is above zero.
- Otherwise the table says **no clear difference**.

The headline is the result at 24 and 48 hours. If Timestral does not beat persistence there, the write-up says so in
those words. The comparison with drift is reported the same way and is secondary.

## 6. Layer 2: the decision

- **Decision times.** The 47 cut-off times at 05:00. Each is treated as a separate loading decision.
- **Actions.** The catalogue in `config/actions.toml`: load today, wait one day, wait two days.
- **Cost model.** `config/costs.toml`. Loading on a given day costs the surcharge of the band that holds the Kaub
  level read at 05:00 local on that day. Waiting itself costs nothing. The agent's task text states the same
  bands and figures.
- **Band table.** Hapag-Lloyd's customer notice of 25 September 2026, table "Kaub levels", the column
  for a 40' container, in euros. No surcharge above 150 cm, 50 at 150 to 131 cm, rising to 1,350 below 25 cm. The
  full table and its address are in `config/costs.toml`. The notice says the table applies from 1 November 2026.
  The backtest uses it for the whole window, 16 to 31 October included, because the carrier's earlier table had no
  figures below 41 cm.
- **Policies.**

| Policy | Action at each decision time |
| --- | --- |
| Default | Load today |
| Agent | The action in the proposal that one run of `hack.agent` stores: Mistral Large 4 (`mistral-large-4`) at reasoning effort `low`, the committed prompt and tools, Timestral's forecast as of the decision time |
| Perfect hindsight | The cheapest of the three given the levels that were then read; the earliest one on a tie |

- **One run per decision time.** No rerun to get a different answer. A run that ends without a valid proposal is
  scored as the default action and counted. A run stopped by a failed call to Mistral is not an answer and is made
  again. Answers are kept in `data/cache/agent/` and committed, so printing the table again makes no new call.
- **Nothing is approved.** The backtest's proposals go to a database of their own (`hack_backtest`). Nobody
  decides them and nothing runs. Every run is traced in Langfuse with the tag `backtest`.
- **Report.** Total cost under each policy. Achievable gain: default minus hindsight. Captured: default minus
  agent. The share captured is the second divided by the first; days on which the agent waited and paid more than
  loading that day would have cost count against it. Those days are also listed as false alarms, with their number
  and their extra cost.
- If the achievable gain is zero, the share is undefined and the table says so.

## 7. What is already known about the held-back period

"Unseen" is not perfectly clean. Before this file was written:

- `HANDOFF.md`, section 7, quotes three held-back levels (58 cm on 29 October, 198 cm on 27 November, 106 cm and
  falling on 3 December). The series was chosen partly because it moved in this period.
- The API pull in `data/raw/` covers 2 November to 3 December and is committed. It and the history download were
  checked for timestamps, gaps, nulls and duplicates, and compared with each other reading by reading.
- No forecast was made from a held-back time, no held-back reading was loaded into ClickHouse, and no prompt,
  threshold or setting was chosen with held-back data. The agent's prompt was tried on 4 to 8 October, and with
  the cost table on 16 July to 13 August 2026.
- The band table was published on 25 September 2026, before the held-back period. It was picked on 4 December
  without any held-back level being looked at, but with the three levels above known.

Two things are not known:

- Timestral's training data. It may include the development readings, so results on the development period are a
  check of the harness, not evidence.
- Where Mistral Large 4's training data ends. If it reaches past 15 October 2026, layer 2 is not on unseen data
  for that model.

## 8. Not covered

- Other gauges, other series, covariates, coarser steps or horizons beyond 64 hours.
- Whether the surcharge bands describe any real shipper's costs. With no cost of waiting, the only way waiting
  can lose is the level falling into a dearer band.
- More than one sample of the agent per decision time.

## 9. Settled by Alex

All on Friday 4 December 2026, before anything ran on the held-back period: the first five at about 11:50, the
band table at 12:40.

| Item | Decision |
| --- | --- |
| Waiting cost per day | Zero |
| Default policy | Load today |
| Agent's reasoning effort in the backtest | `low` |
| Drift baseline | Stays |
| History handed to Timestral | 4,096 readings. 8,192 was about 0.3 cm better at 24 hours on development data and was not taken |
| Band table | The one in section 6, the 40' column, for the whole held-back window |

Nothing is open.

## 10. Changes after this is in force

Any change to this file after the held-back run is listed here with its date and reason, and the results say which
version they were made under.

None.
