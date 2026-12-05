# Pre-registration of the prices backtest

Status: in force

What the backtest on day-ahead electricity prices measures and how, written before anything ran on the held-back
days. It is not in force. Alex puts it in force by settling what is still open in section 9, changing the status
line to `in force` and committing it together with the code, the prompt, `config/battery.toml` and the action list
the backtest runs with. Until then no price after 15 October 2026 is loaded into ClickHouse:
`scripts/load_prices.py --held-back` refuses.

`PREREG.md` is the pre-registration of the Rhine backtest. This file changes nothing in it.

Drafted Saturday 5 December 2026, 11:52, by Claude, at Alex's request. Changed at 12:09 for what Alex settled
between 11:55 and 12:10: Germany-Luxembourg as the zone, and the items in section 9.

`GLOSSARY.md` has the words: a zone, an action, a policy.

## 1. Question

1. **Forecast.** Does Timestral-209M forecast tomorrow's day-ahead prices better than two naive baselines?
2. **Decision.** Does the agent's choice of an action for the battery earn more than the same action taken every
   day, and how much of the gain that perfect hindsight would have made does it capture?

## 2. Series

- Day-ahead electricity price for the zone Germany-Luxembourg (`PRICE_DE_LU`), in EUR/MWh, one price every 15
  minutes, from Energy-Charts (`https://api.energy-charts.info/price`), stored in UTC.
- France (`PRICE_FR`) is a stretch goal. If it is run, it gets layer 1 only, reported beside Germany-Luxembourg.
- One source and one download for each series (`scripts/pull_prices.py`). The series start on 1 October 2025
  local time, the first delivery day with 15-minute prices.
- Prices alone. No weather, no generation, no load, no gas price, no calendar, no other zone's price. Section 8
  says what happens when an input is added.

## 3. Development period and held-back period

| Period | Delivery days | Used for |
| --- | --- | --- |
| Development | up to 15 October 2026 (last price at 23:45 local) | Everything that is chosen: prompts, the action list, the battery's figures, the naive action, thresholds, this file |
| Held back | 16 October 2026 to the last whole delivery day in the download named in section 9 | The backtest, once |

- Timestral was released on 15 October 2026, so it cannot have been trained on the held-back prices.
- A forecast for a held-back day uses every price before that day as history, including earlier held-back days.
  That is how the forecast would have been made on the day.
- A newer download extends the held-back period by the days it adds. Nothing else in this file changes with it.

## 4. Decision time

- One decision for every delivery day D of the held-back period, in local time (Europe/Berlin).
- The prices of D are set in an auction around noon on the day before, D-1. By then every price of D-1 is known,
  because D-1 was auctioned a day earlier. So the forecast for D may use the prices up to the last one of D-1,
  at 23:45 local, and nothing later.
- The forecast covers the whole of D: 96 prices, or 100 on 25 October 2026, when the clocks go back.
- No day is left out for any other reason. If a price needed to score a day is missing, that day is dropped and
  the table says how many were.
- **France has no price for delivery day 21 November 2026** in the download. If France is run, the same
  quarter-hours of 14 November stand in for that day in the history the model is given, so that its steps are
  even, and 21 November itself is not scored. Germany-Luxembourg has every price.

## 5. Layer 1: the forecast

**Forecast under test.** `aiForecast()` in ClickHouse calling Timestral-209M (`timestral-209m`) once per delivery
day and series, with the 4,096 prices up to the end of D-1 (42.7 days) as history and the prices of D ahead. The
rows are kept in `forecast_steps`. This is the forecast the agent's figures are worked out from.

**Baselines.** Both use only prices known at the decision time.

| Baseline | Forecast for each quarter-hour of D |
| --- | --- |
| Same quarter-hour yesterday | The price at the same local time on D-1 |
| Same quarter-hour a week before | The price at the same local time on D-7 |

**Metrics, per series, over all held-back days.**

| Metric | Definition |
| --- | --- |
| Mean absolute error | Of Timestral's median and of each baseline, in EUR/MWh, over every quarter-hour |
| Pinball loss | Mean over the levels 0.1, 0.5 and 0.9. A baseline is one number, so it is scored as that number at every level |
| 80% interval coverage | Share of prices between Timestral's 10% and 90% quantiles, bounds included |
| 98% interval coverage | The same for the 1% and 99% quantiles |

Errors are in EUR/MWh, never in percent: prices go to zero and below.

**What counts as better.** For each baseline, the difference in mean absolute error between Timestral and that
baseline, with a 90% interval from a block bootstrap: whole days are resampled in blocks of 5 consecutive days,
2,000 times, with a fixed seed.

- Timestral **beats** a baseline if the whole interval is below zero.
- It **loses** if the whole interval is above zero.
- Otherwise the table says **no clear difference**.

The headline is Germany-Luxembourg, and it says "beats naive" only if Timestral beats both baselines. If it does
not, the write-up says so in those words.

## 6. Layer 2: the decision

- **Decisions.** One per held-back delivery day, on `PRICE_DE_LU`.
- **Battery and actions.** `config/battery.toml` as committed with this file in force: 10 MWh, 5 MW, 90%
  round-trip efficiency, at most one cycle a day. The actions are its fixed list: `hold`, and pairs of a charge
  window and a later discharge window on the same day.
- **Value.** `hack/battery.py`: what the action earns in euros on the prices D actually had. Energy bought in the
  charge window at that window's prices, energy sold in the discharge window at its prices, the efficiency loss
  applied once. `hold` earns 0. The battery is assumed to buy and sell at the auction's price without moving it.
  No grid fees, no taxes, no wear.
- **Policies.**

| Policy | Action for each day D |
| --- | --- |
| Naive | The same action every day: the one that earned most over the development period, named in section 9 before the run |
| Forecast only | The action that earns most on Timestral's median forecast for D. No language model |
| Agent | The action in the proposal that one run of the agent stores: Mistral Large 4 (`mistral-large-4`) at reasoning effort `low`, the committed prompt and tools |
| Perfect hindsight | The action from the list that earned most on the prices D had |

- **The ceiling** is not a policy: the best free pair of a charge block and a later discharge block of the same
  length, on the prices D had. It shows what the fixed list gives up.
- **What the agent is shown.** For each action on the list, the euros it earns on Timestral's forecast for D in
  three cases: the median; a low case, charging at the 90% quantile and selling at the 10% quantile; and a high
  case, the other way round. It proposes one action.
- **The risk checker** flags a proposal whose action loses money in the low case. A flag changes no action and
  blocks nothing: its flags are counted, and the table shows what the flagged proposals earned against `hold`.
- **Ties** go to the action that comes first in the list, and `hold` comes first.
- **One run per day.** No rerun to get a different answer. A run that ends without a valid proposal is scored as
  `hold` and counted. A run stopped by a failed call to Mistral is not an answer and is made again. Answers are
  kept on disk and committed, so printing the table again makes no new call.
- **Nothing is approved.** The backtest's proposals go to a database of their own. Nobody decides them and nothing
  runs. Every run is traced in Langfuse with the tag `backtest`.
- **Report.** Total euros under each policy. Achievable gain: hindsight minus naive. Captured: agent minus naive.
  The share captured is the second divided by the first. Days on which the agent's action lost money, or earned
  less than the naive one, are listed as misses with their number and their cost.
- **3 and 4 December 2026 are reported by name**, whatever the agent did on them: section 7 says why.
- If the achievable gain is zero, the share is undefined and the table says so.

## 7. What is already known about the held-back period

"Unseen" is not perfectly clean. Before this file was written:

- **The idea was chosen knowing that prices spiked on 3 December.** The team's diagrams name "the 3 Dec price
  spike" as the story.
- **A teammate ran a first backtest of this idea before the event, on 3 December**, picked because it was the
  most striking day. Whether it also covered later days is not known to the author. Alex to state it here.
- **Five days of held-back prices were looked at on 5 December at 11:16**, to check the feed: the lowest, mean and
  highest price of each day from 1 to 5 December, for France and for Germany-Luxembourg. They showed 3 and 4
  December far above the days before.
- **The zone was chosen with one held-back figure in view**: Germany-Luxembourg's highest price on 3 December
  (994 EUR/MWh) against France's (865). The other reasons given were Germany's larger share of wind and solar,
  and that France has a held-back day with no prices.
- **The generation feed for 3 and 4 December was read at 11:37** for its step and its missing values only.
- **`scripts/pull_prices.py` downloads the whole series**, held-back days included, and counts readings, gaps,
  duplicates and nulls in it. It prints no price.
- No forecast was made from a held-back day in this repo, no held-back price was loaded into ClickHouse, and the
  action list was written from how day-ahead prices usually move, not from our prices.

Two things are not known:

- Timestral's training data. It may include the development prices, so results on the development period are a
  check of the harness, not evidence.
- Where Mistral Large 4's training data ends. If it reaches past 15 October 2026, layer 2 is not on unseen data
  for that model.

## 8. Not covered

- **Inputs beyond the price.** Weather is the team's next input. A forecast that is also given weather,
  generation, load, a calendar or another zone's price is not part of this file. It is developed on development
  days only and added in section 10 before it is run on a held-back day.
- Other zones, coarser steps, horizons beyond the next delivery day, and the intraday market.
- Whether the battery's figures describe any real operator, and whether a 5 MW bid would move the price.
- An action that spans midnight or cycles more than once a day.
- More than one sample of the agent per day.

## 9. Settled by Alex, and what is still open

Settled on Saturday 5 December 2026, between 11:55 and 12:10, before any held-back price was loaded:

| Item | Decision |
| --- | --- |
| Zone | Germany-Luxembourg. France is a stretch goal and gets layer 1 only |
| Battery | 10 MWh, 5 MW, 90% round-trip efficiency, one cycle a day. The last three are assumptions |
| Action list | Left to the draft's author: the list in `config/battery.toml`, checked once against development prices and then frozen |
| Naive policy | The same action every day: the one that earned most over the development period |
| Policies in the table | Naive, forecast only, agent, perfect hindsight |
| "Beats naive" | Both baselines must be beaten |
| Agent's reasoning effort in the backtest | `low` |
| A run with no valid proposal | Scored as `hold` |
| The risk checker | Flags, never blocks |
| Inputs | Prices alone first; weather after, by section 8 |

Still open. Each proposal is the draft's, not a decision:

| Item | Proposal |
| --- | --- |
| Download and last held-back day | The download made when this is put in force; its last whole delivery day |
| The naive action's id | Measured by vertical 2: `midday_to_evening`, the action that earned most over the development days (342,487 EUR over 380 days of `PRICE_DE_LU`, 1 October 2025 to 15 October 2026) |
| The check of the action list | Measured by vertical 2: on German development prices the list reaches 89.0% of the ceiling (the best free pair of blocks) over 380 days. No window was changed |
| History handed to Timestral | 4,096 prices |
| What the teammate's earlier backtest covered | To be stated in section 7 |

## 10. Changes after this is in force

Any change to this file after the held-back run is listed here with its date and reason, and the results say which
version they were made under.

None.
