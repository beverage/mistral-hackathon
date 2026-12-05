# 4. Technical specification

## Data and its preparation
<Loading into hack.points. Profile of each series: gaps, step, ranges. Correlation on differences, not levels,
to drop series that say the same thing. Lagged correlation to find inputs that lead the target. Calendar inputs.
Every choice made on the development period only.>

## Tables in ClickHouse

| Table | One row is | Written by |
| --- | --- | --- |
| <name> | <...> | <module> |

<Every stored forecast records when it was made and which Timestral size made it.>

## Forecasts
<Which series, which SQL (aiForecast or aiForecastMultivariate), context length, horizon, which inputs.>

## Agents

| Agent | Role | Model | Tools | Hands off to |
| --- | --- | --- | --- | --- |
| <orchestrator> | <...> | mistral-large-4 | <...> | <...> |

<Which steps stop and wait for a person.>

## Tracing and evaluation
<What one trace holds, the scores (for example critic_verdict, human_decision, an outcome score), the cost per
run.>

## Backtest
<Development and held-back periods, baselines, metrics, and the pre-registration it follows.>

## What is reused from the repo
<Modules of hack/ kept as they are, and those that change.>
