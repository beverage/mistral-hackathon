# Vertical 1, data and forecast: where it stands (Saturday 5 December 2026, 15:15)

Quentin's vertical. Germany-Luxembourg only: France is cut (`docs/decisions/`).

## What is in ClickHouse Cloud (`wrnn1tgoa3`, database `hack`)

| Table | Series or arm | Rows | Up to |
| --- | --- | --- | --- |
| `points` | `PRICE_DE_LU`, one price every 15 minutes, UTC | 41,380 | 5 Dec 22:45 UTC, no gap |
| `points` | nine `WX_<HAMBURG,BERLIN,MUNICH>_<TEMP,WIND,SOLAR>`, weather forecast the day before (Open-Meteo) | 41,952 each | 5 Dec 23:45 UTC |
| `forecast_steps` | arm `prices_only`, model `timestral-209m-local` | 388 days | 13 Nov 2025 to 5 Dec 2026 |
| `forecast_steps` | arm `with_weather`, model `timestral-209m-local-weather` | 388 days | the same |

The weather has no table of its own: it is nine series in `points`, beside the price. The held-back days
(after 15 October) were loaded once `PREREG-PRICES.md` was in force (#37, #40).

## The forecast's error, EUR/MWh

| Days | Timestral, prices only | Timestral + weather | Same quarter-hour yesterday | A week before |
| --- | --- | --- | --- | --- |
| Development, 337 days | 21.2 | **19.9** | 31.1 | 38.2 |
| Held back, 16 Oct to 5 Dec, 51 days | **36.8** | 39.5 | 55.3 | 86.3 |

- Both arms beat both baselines, on both periods.
- **A miss:** the weather helps on the year (-1.29, interval [-1.96, -0.63]) and hurts on the held-back days
  (+2.72, [+0.69, +4.97]). The agent and the backtest read `prices_only`, the default of `steps_for`.
- The q10-q90 band holds 70 to 74% of held-back prices, against 80% expected: too narrow. `clip_nonnegative=True`
  clips the forecast at 0 although German prices go negative; not changed, PREREG.

## The forecast's chosen action against hindsight's (exploratory, not in PREREG-PRICES)

`scripts/confusion_actions.py` (#43): per day, the action with the highest median against the best action after
the fact. No Mistral call.

| Days | Right action | Forecast only | Naive (`midday_to_evening`) | Hindsight |
| --- | --- | --- | --- | --- |
| Development, 337 | 72% | 365,542 EUR | 325,508 EUR | 376,973 EUR |
| Held back, 51 | 57% | **43,989 EUR** | **12,136 EUR** | 48,233 EUR |

On held-back days the forecast keeps 91% of hindsight's euros; the naive policy, fixed on the summer-heavy year,
keeps 25%. Wrong picks are mostly a neighbouring action, so they cost little.

## Commands

```
uv run python -I scripts/load_prices.py --held-back       # prices, once PREREG-PRICES is in force
uv run python -I scripts/load_weather.py --held-back      # weather, the same
uv run python -m hack.price_forecast --days 51 --last 2026-12-05 --arm prices_only   # the error table
PYTHONPATH=. uv run python scripts/confusion_actions.py   # the action matrix
```

The forecasts themselves are made on a laptop with a GPU (`scripts/local_timestral_weather.py`, `--no-weather`
for prices only), then stored with `hack.price_forecast --load-local <folder> --arm <arm> --model <name>`.
