-- Forecasts shown to a model, its proposals, the human decisions on them, and
-- the dry-run action log. Same ClickHouse and database as the series.
--
-- All four tables are append-only. A proposal's status is not stored: it is
-- "pending" until a row in `decisions` names it, then "approved" or "rejected",
-- and "executed" once `action_log` has its dry run. The database name is a
-- parameter so that the tests can use a scratch database.
CREATE DATABASE IF NOT EXISTS {db:Identifier};

CREATE TABLE IF NOT EXISTS {db:Identifier}.forecasts
(
    forecast_id String,
    created_at  DateTime64(3, 'UTC') DEFAULT now64(3),
    series      LowCardinality(String),
    asof        DateTime('UTC'),
    horizon     UInt32,
    shown       String
)
ENGINE = MergeTree
ORDER BY (created_at, forecast_id);

CREATE TABLE IF NOT EXISTS {db:Identifier}.proposals
(
    proposal_id String,
    created_at  DateTime64(3, 'UTC') DEFAULT now64(3),
    forecast_id String,
    series      LowCardinality(String),
    asof        DateTime('UTC'),
    action_id   LowCardinality(String),
    reason      String,
    figures     String,
    proposed_by LowCardinality(String),
    trace_id    String DEFAULT ''  -- the Langfuse trace the proposal was made in
)
ENGINE = MergeTree
ORDER BY (created_at, proposal_id);

CREATE TABLE IF NOT EXISTS {db:Identifier}.decisions
(
    proposal_id String,
    decision    Enum8('approved' = 1, 'rejected' = 2),
    decided_by  String,
    decided_at  DateTime64(3, 'UTC') DEFAULT now64(3),
    note        String DEFAULT ''
)
ENGINE = MergeTree
ORDER BY (proposal_id, decided_at);

CREATE TABLE IF NOT EXISTS {db:Identifier}.action_log
(
    proposal_id String,
    action_id   LowCardinality(String),
    executed_at DateTime64(3, 'UTC') DEFAULT now64(3),
    dry_run     UInt8,
    message     String
)
ENGINE = MergeTree
ORDER BY (proposal_id, executed_at);
