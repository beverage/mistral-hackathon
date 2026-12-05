# Vertical 1: data and forecast (Quentin)

**Goal.** Every delivery day has one stored Timestral forecast of `PRICE_DE_LU`, and one table says how far off it
was against two naive baselines.

**Done when** `uv run python -m hack.price_forecast --days 60` prints the error table for the last 60 development
days and the same command run again makes no model call.

## Start from

- `hack.points` holds `PRICE_DE_LU` and `PRICE_FR`: 36,480 prices each, 30 September 2025 22:00 to 15 October 2026
  21:45 UTC, no gaps (`scripts/pull_prices.py`, `scripts/load_prices.py`, on `main`).
- `sql/forecast_steps.sql` is the table. `sql/forecast_weather.sql` already inserts into it, with or without a
  second series as an input: with `weather = ''` and both `warm_` parameters at 0 it is a prices-only forecast.
- `hack/coldsnap.py` is a working driver of that SQL: it finds which forecasts are missing, makes them, and scores
  them in SQL. Copy its shape, not its windows.
- `hack/backtest.py` has `pinball()`, `interval()` (the block bootstrap) and `verdict()`: import them.

## You give

Seam 1 in `README.md`: the rows in `hack.forecast_steps` and the two functions in `hack/price_forecast.py`. And
seam 5: `docs/forecast-prices-dev.txt`.

## Files

Yours: `hack/price_forecast.py` (new), `sql/forecast_prices_error.sql` (new), `tests/test_price_forecast.py`
(new), `scripts/pull_prices.py`, `scripts/load_prices.py`, and later `scripts/pull_weather.py`,
`scripts/load_weather.py`. Edit `sql/forecast_weather.sql` only if it cannot do the job as it is, and say so in
the room. Not yours: `hack/forecast.py`, `hack/tools.py`, `hack/battery.py`, `sql/forecast_steps.sql`.

## Steps

1. **`asof_for(day)` and one stored forecast.** Create the table in `hack` from `sql/forecast_steps.sql`. Store the
   forecast for 15 October 2026: `arm = 'prices_only'`, `asof = 2026-10-14 21:45:00`, context 4,096, horizon 96.
   *Check:* a test that `asof_for` is right on a summer day, a winter day, 29 March 2026 (92 quarter-hours) and
   25 October 2026 (100); and `SELECT count() FROM hack.forecast_steps WHERE series = 'PRICE_DE_LU'` gives 96.
2. **`steps_for(day, series, arm)`.** Reads the rows; makes and stores them first if they are missing; never stores
   the same `(arm, series, asof)` twice. *Check:* a second call makes no model call. Open the pull request here:
   verticals 2 and 3 are waiting for this one.
3. **The error table**, in SQL over `forecast_steps` joined to `hack.points`, per series: mean absolute error in
   EUR/MWh of the median, of "same quarter-hour yesterday" and of "a week before" (same local time on D-1 and
   D-7); pinball loss at 0.1, 0.5 and 0.9; share of prices inside q10 to q90 and inside q01 to q99. Then the 90%
   interval on each difference with `backtest.interval()`: blocks of 5 days, 2,000 resamples, fixed seed.
   `PREREG-PRICES.md` section 5 has the definitions. *Check:* a test on made-up rows with a known answer.
4. **Sixty days, then the year.** `--days 60` first (17 August to 15 October 2026), save the output as
   `docs/forecast-prices-dev.txt`, and write the seconds per forecast in `docs/timings.md`. Then every development
   day from 13 November 2025 on (the first with 4,096 prices before it), in the background.
5. **Held-back days**, only once `PREREG-PRICES.md` reads `Status: in force` on `main`:
   `uv run python -I scripts/load_prices.py --held-back`, then the same table, once, into
   `docs/forecast-prices-held-back.txt`.
6. **Weather, as arm `with_weather`**, development days only, after step 4. Series named `WX_…` in `hack.points`,
   15-minute step, covering the history and the day ahead. Compare the two arms in the same table.
7. **France** (`PRICE_FR`), layer 1 only, if there is time. 21 November 2026 has no price: section 4 of the
   pre-registration says what stands in.

## Defaults

- The table is always in the database `hack`, not `HACK_DB`: forecasts are shared data, like the series.
- 4,096 prices of history (42.7 days), the model `timestral-209m`.
- Weather: temperature, wind speed and solar radiation for Hamburg, Berlin and Munich. **Open, Alex's:** whether
  it must be the forecast as it was issued on D-1. A measured value for D is a perfect weather forecast and would
  flatter the result, so say which one the table used.

## Traps

- Local days, UTC storage. Germany is UTC+2 in summer and UTC+1 in winter: never slice a day with a fixed offset.
- `forecast_steps` is append-only. A second insert of the same forecast doubles every row and halves no error.
- Errors in EUR/MWh, never percent: prices reach zero and go below.
- The model service forecasts at most 256 steps and the SQL call gives up after 190 s.
- No price after 15 October is loaded, printed or plotted before step 5. `load_prices.py` refuses, and so do you.
