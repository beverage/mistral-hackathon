-- Forecasts kept one row per step, so that SQL can score them against the
-- readings. Append-only. `made_at` and `model` say when each forecast was made
-- and which model made it. The database name is a parameter.
CREATE DATABASE IF NOT EXISTS {db:Identifier};

CREATE TABLE IF NOT EXISTS {db:Identifier}.forecast_steps
(
    arm     LowCardinality(String),  -- which way of forecasting: see hack/coldsnap.py
    series  LowCardinality(String),
    asof    DateTime('UTC'),         -- the last reading the model saw
    step    UInt32,
    ts      DateTime('UTC'),         -- the time this row forecasts
    median  Float64,
    q10     Float64,
    q90     Float64,
    q01     Float64,
    q99     Float64,
    model   LowCardinality(String),
    made_at DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (arm, series, asof, step);
