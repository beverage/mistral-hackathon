-- Quantile forecast of one series, from SQL. One model call.
--
-- Parameters (ClickHouse query parameters, param_<name> on the URL):
--   series    name in hack.points, for example KAUB_W
--   asof      time of the last reading the model may see, UTC
--   context   number of readings handed to the model (8 to 8192)
--   horizon   steps to forecast (1 to 256)
--   step_s    seconds between readings (900 for the 15-minute gauges)
--
--   curl -sS 'http://127.0.0.1:8125/?param_series=KAUB_W&param_asof=2026-10-08%2003:00:00&param_context=4096&param_horizon=96&param_step_s=900' \
--     --data-binary @sql/forecast.sql
--
-- The history is the last `context` rows up to `asof`. A series with missing
-- readings must be filled first, or the steps handed to the model are uneven.
WITH
    (
        SELECT arrayMap(p -> p.2, arraySort(p -> p.1, groupArray((ts, value))))
        FROM
        (
            SELECT ts, value
            FROM hack.points
            WHERE series = {series:String} AND ts <= {asof:DateTime('UTC')}
            ORDER BY ts DESC
            LIMIT {context:UInt32}
        )
    ) AS history
SELECT
    step,
    {asof:DateTime('UTC')} + step * {step_s:UInt32} AS ts,
    round(p.expected, 1) AS median,
    round(aiForecastQuantile(p, 0.1), 1) AS q10,
    round(aiForecastQuantile(p, 0.9), 1) AS q90,
    round(aiForecastQuantile(p, 0.01), 1) AS q01,
    round(aiForecastQuantile(p, 0.99), 1) AS q99
FROM (SELECT aiForecast(history, {horizon:UInt32}) AS forecast)
ARRAY JOIN forecast AS p, arrayEnumerate(forecast) AS step
ORDER BY step
FORMAT TSVWithNames
