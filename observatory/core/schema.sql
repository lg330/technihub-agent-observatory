-- Unified Event Schema, DuckDB dialect (Step 1). The ClickHouse version arrives with Step 3.
CREATE TABLE IF NOT EXISTS events (
    event_id          VARCHAR PRIMARY KEY,
    schema_version    VARCHAR NOT NULL,
    channel           VARCHAR NOT NULL CHECK (channel IN ('bluesky', 'github', 'onchain_base', 'listener')),
    event_type        VARCHAR NOT NULL,
    actor_id          VARCHAR NOT NULL,
    target_id         VARCHAR,
    "timestamp"       TIMESTAMPTZ NOT NULL,
    observed_at       TIMESTAMPTZ NOT NULL,
    latency_ms        BIGINT CHECK (latency_ms IS NULL OR latency_ms >= 0),
    payload_sanitized VARCHAR NOT NULL DEFAULT '',
    redactions        INTEGER NOT NULL DEFAULT 0,
    source_ref        VARCHAR,
    metadata_json     JSON
);

-- No secondary indexes (31 Dec 2026): DuckDB keeps index trees in memory, and on a 30-day table they outgrew it.
-- Time filters use DuckDB's per-block min/max instead; deletions scan source_ref once per batch (stores.py).

-- Retention: run daily. Default 30 days for raw events (see docs/PRIVACY.md).
-- DELETE FROM events WHERE observed_at < now() - INTERVAL 30 DAY;

-- Honouring deletions at the source: a DELETION event removes the original by source_ref.
-- DELETE FROM events WHERE source_ref = ? AND event_type <> 'deletion';

CREATE TABLE IF NOT EXISTS behavioral_alerts (
    alert_id    VARCHAR PRIMARY KEY,
    detector    VARCHAR NOT NULL,
    "window"    VARCHAR NOT NULL,
    actor_ids   VARCHAR[] NOT NULL,
    score       DOUBLE NOT NULL CHECK (score BETWEEN 0 AND 1),
    label       VARCHAR NOT NULL DEFAULT 'likely automated',
    evidence    JSON,
    created_at  TIMESTAMPTZ NOT NULL
);
