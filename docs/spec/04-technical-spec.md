# 4. Technical specification

```mermaid
flowchart LR
  RAW["TODO: raw files"] --> LOAD["loader"] --> PTS[("hack.points")]
  PTS --> PREP["TODO: preparation, in SQL"] --> FC["aiForecast (Timestral)"] --> FT[("forecasts")]
  FT --> AG["agents (mistral-large-4)"] --> PR[("proposals")]
  PR --> DEC["hack/decide.py (a person)"] --> DL[("decisions, action_log")]
  AG -. traces, costs, scores .-> LF["Langfuse"]
```

## Data and its preparation
<Loading into hack.points. Profile of each series: gaps, step, ranges. Correlation on differences, not levels,
to drop series that say the same thing. Lagged correlation to find inputs that lead the target. Calendar inputs.
Every choice made on the development period only.>

## Tables in ClickHouse

| Table | One row is | Written by |
| --- | --- | --- |
| <name> | <...> | <module> |

```mermaid
erDiagram
  points ||--o{ forecasts : series
  forecasts ||--o{ proposals : forecast_id
  proposals ||--o{ reviews : proposal_id
  proposals ||--o{ decisions : proposal_id
  proposals ||--o| action_log : proposal_id
```

<Every stored forecast records when it was made and which Timestral size made it.>

## Forecasts
<Which series, which SQL (aiForecast or aiForecastMultivariate), context length, horizon, which inputs.>

## Agents

| Agent | Role | Model | Tools | Hands off to |
| --- | --- | --- | --- | --- |
| <orchestrator> | <...> | mistral-large-4 | <...> | <...> |

```mermaid
flowchart TD
  O["TODO: orchestrator"] --> F["forecaster: Timestral via SQL"]
  O --> PROP["proposer: one action from the catalogue"]
  F --> PROP
  PROP --> CR["critic: agree or concern"]
  CR --> H{{"a person approves?"}}
  H -- yes --> X["dry run, action_log"]
  H -- no --> R["rejected, kept"]
```

<Which steps stop and wait for a person.>

## Tracing and evaluation
<What one trace holds, the scores (for example critic_verdict, human_decision, an outcome score), the cost per
run.>

## Backtest
<Development and held-back periods, baselines, metrics, and the pre-registration it follows.>

## What is reused from the repo
<Modules of hack/ kept as they are, and those that change.>
