-- Quantile forecast of one series, with or without a weather series as an input
-- the model may see into the future, stored one row per step. One model call.
--
-- Parameters (ClickHouse query parameters, param_<name> on the URL):
--   db            database of the forecast_steps table (sql/forecast_steps.sql)
--   arm           a label for this way of forecasting, kept with every row
--   series        name in hack.points, for example ERCOT_TOTAL
--   weather       name in hack.points of the weather series, or '' for none
--   asof          time of the last reading the model may see
--   context       number of readings handed to the model
--   horizon       steps to forecast
--   step_s        seconds between readings (3600 for the hourly Texas series)
--   warm_day1     degrees added to the weather on the first day after `asof`
--   warm_per_day  degrees more for each further day
--   model         what the model service runs, kept with every row
--
-- The weather covers the history and the horizon, as aiForecastMultivariate asks
-- of an input that is known in advance. With warm_day1 and warm_per_day at 0 the
-- model is shown the weather as it was later measured: a perfect weather
-- forecast, which nobody has. The two parameters make it wrong the way a real
-- forecast is, by more the further ahead.
--
-- Both series must have every reading: a gap makes the arrays uneven.
INSERT INTO {db:Identifier}.forecast_steps (arm, series, asof, step, ts, median, q10, q90, q01, q99, model)
WITH
    {asof:DateTime('UTC')} AS cut,
    (
        SELECT arrayMap(p -> p.2, arraySort(p -> p.1, groupArray((ts, value))))
        FROM hack.points
        WHERE series = {series:String}
          AND ts > cut - {context:UInt32} * {step_s:UInt32} AND ts <= cut
    ) AS history,
    (
        SELECT arrayMap(p -> p.2, arraySort(p -> p.1, groupArray((ts, shown))))
        FROM
        (
            SELECT
                ts,
                value + if(ts > cut,
                           {warm_day1:Float64}
                               + {warm_per_day:Float64} * intDiv(greatest(toInt64(ts - cut) - 1, 0), 86400),
                           0) AS shown
            FROM hack.points
            WHERE series = {weather:String}
              AND ts > cut - {context:UInt32} * {step_s:UInt32}
              AND ts <= cut + {horizon:UInt32} * {step_s:UInt32}
        )
    ) AS weather
SELECT
    {arm:String},
    {series:String},
    cut,
    step,
    cut + step * {step_s:UInt32},
    round(p.expected, 1),
    round(aiForecastQuantile(p, 0.1), 1),
    round(aiForecastQuantile(p, 0.9), 1),
    round(aiForecastQuantile(p, 0.01), 1),
    round(aiForecastQuantile(p, 0.99), 1),
    {model:String}
FROM
(
    SELECT aiForecastMultivariate(
        [history],
        {horizon:UInt32},
        CAST([], 'Array(Array(Float64))'),
        if({weather:String} = '', CAST([], 'Array(Array(Float64))'), [weather])
    )[1] AS forecast
)
ARRAY JOIN forecast AS p, arrayEnumerate(forecast) AS step
