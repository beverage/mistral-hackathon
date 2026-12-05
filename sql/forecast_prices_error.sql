-- One row per forecast quarter-hour of the delivery days asked for: the price, Timestral's quantiles, and the
-- two baselines of PREREG-PRICES.md section 5, the price at the same local time on D-1 and on D-7.
-- hack/price_forecast.py scores the rows.
--
-- Parameters:
--   db         database of forecast_steps (hack, or a test's scratch database)
--   points_db  database of points (hack, or a test's scratch database)
--   arm, series
--   first, last  delivery days, local dates in Europe/Berlin, both included
--
-- Days are matched on local date and clock time, never on a fixed offset in UTC. On the day the clocks go
-- back, 02:00 to 02:45 happen twice: a baseline taken from that day is the mean of the two. On the day after
-- the clocks go forward, D-1 has no 02:00 to 02:45, so those quarter-hours have no baseline and are left out
-- (the same for D-7 a week later): 4 quarter-hours twice a year.
-- A forecast stored twice by mistake is counted once (LIMIT 1 BY).
WITH
    prices AS (
        SELECT ts, value,
               toDate(toTimeZone(ts, 'Europe/Berlin')) AS day,
               formatDateTime(toTimeZone(ts, 'Europe/Berlin'), '%H:%i') AS clock
        FROM {points_db:Identifier}.points
        WHERE series = {series:String}
          AND ts >= toDateTime({first:Date}, 'UTC') - INTERVAL 9 DAY
          AND ts < toDateTime({last:Date}, 'UTC') + INTERVAL 2 DAY
    ),
    by_clock AS (
        SELECT day, clock, avg(value) AS value FROM prices GROUP BY day, clock
    ),
    forecast AS (
        SELECT ts, median, q10, q90, q01, q99, day, clock, day - 1 AS day_before, day - 7 AS week_before
        FROM
        (
            SELECT asof, step, ts, median, q10, q90, q01, q99,
                   toDate(toTimeZone(ts, 'Europe/Berlin')) AS day,
                   formatDateTime(toTimeZone(ts, 'Europe/Berlin'), '%H:%i') AS clock
            FROM {db:Identifier}.forecast_steps
            WHERE arm = {arm:String} AND series = {series:String}
            ORDER BY made_at
            LIMIT 1 BY asof, step
        )
        WHERE day BETWEEN {first:Date} AND {last:Date}
    )
SELECT
    toString(f.day) AS day,
    toString(f.ts) AS ts,
    p.value AS price,
    f.median AS median, f.q10 AS q10, f.q90 AS q90, f.q01 AS q01, f.q99 AS q99,
    y.value AS yesterday,
    w.value AS week_before
FROM forecast AS f
INNER JOIN prices AS p ON p.ts = f.ts
INNER JOIN by_clock AS y ON y.day = f.day_before AND y.clock = f.clock
INNER JOIN by_clock AS w ON w.day = f.week_before AND w.clock = f.clock
ORDER BY f.ts
