-- ClickHouse schema (optional back end, compose profile "clickhouse"). Raw data expires after 30 days.
CREATE TABLE IF NOT EXISTS events
(
    event_id          String,
    schema_version    LowCardinality(String),
    channel           LowCardinality(String),
    event_type        LowCardinality(String),
    actor_id          String,
    target_id         Nullable(String),
    timestamp         DateTime64(3, 'UTC'),
    observed_at       DateTime64(3, 'UTC'),
    latency_ms        Nullable(UInt64),
    payload_sanitized String CODEC(ZSTD(3)),
    redactions        UInt16,
    source_ref        Nullable(String),
    metadata_json     String CODEC(ZSTD(3))
)
ENGINE = ReplacingMergeTree(observed_at)
PARTITION BY toYYYYMM(timestamp)
ORDER BY (channel, actor_id, timestamp, event_id)
TTL toDateTime(observed_at) + INTERVAL 30 DAY DELETE;

CREATE TABLE IF NOT EXISTS edges
(
    actor_id   String,
    target_id  String,
    channel    LowCardinality(String),
    event_type LowCardinality(String),
    timestamp  DateTime64(3, 'UTC'),
    latency_ms Nullable(UInt64),
    event_id   String
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(timestamp)
ORDER BY (actor_id, target_id, timestamp)
TTL toDateTime(timestamp) + INTERVAL 30 DAY DELETE;

-- Hourly pair counts for fast graph queries (Step 5 reads this first).
CREATE MATERIALIZED VIEW IF NOT EXISTS edges_hourly
ENGINE = SummingMergeTree
PARTITION BY toYYYYMM(hour)
ORDER BY (channel, actor_id, target_id, hour)
AS SELECT channel, actor_id, target_id, toStartOfHour(timestamp) AS hour,
          count() AS interactions, sum(ifNull(latency_ms, 0)) AS latency_sum_ms
FROM edges GROUP BY channel, actor_id, target_id, hour;

CREATE TABLE IF NOT EXISTS behavioral_alerts
(
    alert_id   String,
    detector   LowCardinality(String),
    window     LowCardinality(String),
    actor_ids  Array(String),
    score      Float32,
    label      String,
    evidence   String,
    created_at DateTime64(3, 'UTC')
)
ENGINE = MergeTree
ORDER BY (detector, created_at);

-- Read-only user for the public dashboard (password supplied at deploy time).
-- CREATE USER IF NOT EXISTS dashboard IDENTIFIED BY '...' SETTINGS readonly = 1;
-- GRANT SELECT ON default.edges_hourly TO dashboard; GRANT SELECT ON default.behavioral_alerts TO dashboard;
