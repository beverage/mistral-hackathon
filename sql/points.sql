-- Every time series lives in one table, in the ClickHouse that has the forecast
-- functions (port 8125). `series` names what is measured, for example KAUB_W.
-- Times are UTC. One partition per series, so a series is reloaded by dropping
-- its partition and inserting again.
CREATE DATABASE IF NOT EXISTS hack;

CREATE TABLE IF NOT EXISTS hack.points
(
    series LowCardinality(String),
    ts     DateTime('UTC'),
    value  Float64
)
ENGINE = MergeTree
PARTITION BY series
ORDER BY (series, ts);
