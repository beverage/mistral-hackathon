-- Forecast every series at once, from SQL, and store the forecasts. One statement:
-- ClickHouse gathers each series' history, calls Timestral through aiForecast()
-- once per series, and writes one row per series and future step into
-- series_forecasts, with when it was made (made_at) and which model made it.
--
-- Parameters (ClickHouse query parameters, param_<name> on the URL):
--   run_id    id shared by the rows of this run
--   model     the Timestral size the model service runs, for example timestral-209m
--   asof      time of the last reading the model may see, UTC
--   context   number of readings handed to the model per series (8 to 8192)
--   horizon   steps to forecast (1 to 256)
--   step_s    seconds between readings (900 for the 15-minute gauges)
--
-- The model service takes one call at a time, so the statement runs on one thread.
INSERT INTO {db:Identifier}.series_forecasts (run_id, model, series, asof, step, ts, median, q10, q90, q01, q99)
SELECT
    {run_id:String},
    {model:String},
    series,
    asof,
    step,
    asof + step * {step_s:UInt32},
    round(p.expected, 1),
    round(aiForecastQuantile(p, 0.1), 1),
    round(aiForecastQuantile(p, 0.9), 1),
    round(aiForecastQuantile(p, 0.01), 1),
    round(aiForecastQuantile(p, 0.99), 1)
FROM
(
    SELECT series, asof, aiForecast(history, {horizon:UInt32}) AS forecast
    FROM
    (
        SELECT
            series,
            max(ts) AS asof,
            arrayMap(r -> r.2, arraySort(r -> r.1, groupArray((ts, value)))) AS history
        FROM
        (
            SELECT series, ts, value
            FROM hack.points
            WHERE ts <= {asof:DateTime('UTC')}
            ORDER BY series, ts DESC
            LIMIT {context:UInt32} BY series
        )
        GROUP BY series
        HAVING count() >= 8
    )
)
ARRAY JOIN forecast AS p, arrayEnumerate(forecast) AS step
SETTINGS max_threads = 1
