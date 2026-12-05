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
    shown       String,
    model       LowCardinality(String) DEFAULT ''  -- which Timestral size made it, for example timestral-209m
)
ENGINE = MergeTree
ORDER BY (created_at, forecast_id);

-- Tables made before the model column existed get it here.
ALTER TABLE {db:Identifier}.forecasts ADD COLUMN IF NOT EXISTS model LowCardinality(String) DEFAULT '';

-- A review of a proposal. The reviewer is `risk_checker` (hack/agent.py): a
-- concern when the proposed action loses money in the low case, with a note.
-- Rows from before the battery have the reviewer `critic/<model>`. A review
-- decides nothing: the person sees it beside the proposal.
CREATE TABLE IF NOT EXISTS {db:Identifier}.reviews
(
    proposal_id String,
    reviewed_at DateTime64(3, 'UTC') DEFAULT now64(3),
    reviewer    LowCardinality(String),
    verdict     Enum8('agree' = 1, 'concern' = 2),
    note        String
)
ENGINE = MergeTree
ORDER BY (proposal_id, reviewed_at);

-- Forecasts of every series at once, made by sql/forecast_all.sql: one row per
-- series and future step, with when it was made and by which model.
CREATE TABLE IF NOT EXISTS {db:Identifier}.series_forecasts
(
    run_id   String,
    made_at  DateTime64(3, 'UTC') DEFAULT now64(3),
    model    LowCardinality(String),
    series   LowCardinality(String),
    asof     DateTime('UTC'),
    step     UInt32,
    ts       DateTime('UTC'),
    median   Float64,
    q10      Float64,
    q90      Float64,
    q01      Float64,
    q99      Float64
)
ENGINE = MergeTree
ORDER BY (series, made_at, step);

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
