"""Storage back ends for the stream processor.

DuckDB is the default: one file, no extra service, enough for the first months.
ClickHouse is optional (docker compose profile "clickhouse") for when volume needs it.
Both expose the same three calls, so the consumer does not care which one it talks to.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Iterable, Protocol

from observatory.core.schema import UnifiedEvent

SCHEMA_SQL = Path(__file__).resolve().parents[1] / "observatory" / "core" / "schema.sql"

EDGES_DDL_DUCKDB = """
CREATE TABLE IF NOT EXISTS edges (
    actor_id    VARCHAR NOT NULL,
    target_id   VARCHAR NOT NULL,
    channel     VARCHAR NOT NULL,
    event_type  VARCHAR NOT NULL,
    "timestamp" TIMESTAMPTZ NOT NULL,
    latency_ms  BIGINT,
    event_id    VARCHAR NOT NULL
);
"""
# Indexes that earlier versions created. DuckDB keeps index trees in memory; dropping them keeps the database
# within its memory allowance (31 Dec 2026). The primary key on events stays: it removes duplicates.
OBSOLETE_INDEXES = ("events_actor_time", "events_channel_time", "events_source_ref", "edges_pair")


class Store(Protocol):
    def insert_events(self, events: list[UnifiedEvent]) -> int: ...
    def apply_deletions(self, source_refs: list[str]) -> int: ...
    def insert_edges(self, events: list[UnifiedEvent]) -> int: ...


def edge_rows(events: Iterable[UnifiedEvent]) -> list[tuple]:
    """One directed edge per event that addresses someone (reply, transfer, probe of a path)."""
    rows = []
    for e in events:
        if e.target_id and e.event_type != "deletion":
            rows.append((e.actor_id, e.target_id, e.channel, e.event_type, e.timestamp, e.latency_ms, e.event_id))
    return rows


class DuckDBStore:
    def __init__(self, path: str | None = None):
        import duckdb  # type: ignore

        self.path = path or os.environ.get("OBSERVATORY_DB", "data/observatory.duckdb")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(self.path)
        mem = os.environ.get("OBSERVATORY_DUCKDB_MEMORY", "4GB")    # indexes and checkpoints live in memory; DuckDB's default is 80% of the machine
        if re.fullmatch(r"\d+(\.\d+)?\s?[KMGT]i?B", mem or ""):
            try:
                self.con.execute(f"SET memory_limit = '{mem}'")
            except Exception:
                pass                                     # keep DuckDB's default rather than fail to start
        self.con.execute(SCHEMA_SQL.read_text())
        self.con.execute(EDGES_DDL_DUCKDB)
        for name in OBSOLETE_INDEXES:
            try:
                self.con.execute(f"DROP INDEX IF EXISTS {name}")
            except Exception:
                pass                                     # never block the start over a clean-up step

    def insert_events(self, events: list[UnifiedEvent]) -> int:
        rows = [(e.event_id, e.schema_version, e.channel, e.event_type, e.actor_id, e.target_id, e.timestamp,
                 e.observed_at, e.latency_ms, e.payload_sanitized, e.redactions, e.source_ref,
                 json.dumps(e.metadata_json)) for e in events if e.event_type != "deletion"]
        if rows:
            self.con.executemany("INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        return len(rows)

    def apply_deletions(self, source_refs: list[str]) -> int:
        if not source_refs:
            return 0
        refs = list(dict.fromkeys(source_refs))
        for i in range(0, len(refs), 500):              # one pass over the table per chunk, not one per deletion
            part = refs[i:i + 500]
            self.con.execute(f"DELETE FROM events WHERE source_ref IN ({','.join('?' * len(part))})", part)
        return len(source_refs)

    def insert_edges(self, events: list[UnifiedEvent]) -> int:
        rows = edge_rows(events)
        if rows:
            self.con.executemany("INSERT INTO edges VALUES (?,?,?,?,?,?,?)", rows)
        return len(rows)

    def purge_older_than(self, days: int) -> None:
        self.con.execute(f"DELETE FROM events WHERE observed_at < now() - INTERVAL {int(days)} DAY")
        self.con.execute(f'DELETE FROM edges WHERE "timestamp" < now() - INTERVAL {int(days)} DAY')


class ClickHouseStore:
    """Requires `clickhouse-connect`. Tables come from deploy/clickhouse/init.sql (TTL handles retention)."""

    COLS = ["event_id", "schema_version", "channel", "event_type", "actor_id", "target_id", "timestamp",
            "observed_at", "latency_ms", "payload_sanitized", "redactions", "source_ref", "metadata_json"]

    def __init__(self, url: str | None = None):
        import clickhouse_connect  # type: ignore

        self.client = clickhouse_connect.get_client(dsn=url or os.environ["OBSERVATORY_CLICKHOUSE_URL"])

    def insert_events(self, events: list[UnifiedEvent]) -> int:
        rows = [[e.event_id, e.schema_version, e.channel, e.event_type, e.actor_id, e.target_id, e.timestamp,
                 e.observed_at, e.latency_ms, e.payload_sanitized, e.redactions, e.source_ref,
                 json.dumps(e.metadata_json)] for e in events if e.event_type != "deletion"]
        if rows:
            self.client.insert("events", rows, column_names=self.COLS)
        return len(rows)

    def apply_deletions(self, source_refs: list[str]) -> int:
        if not source_refs:
            return 0
        self.client.command("DELETE FROM events WHERE source_ref IN %(refs)s", parameters={"refs": source_refs})
        return len(source_refs)

    def insert_edges(self, events: list[UnifiedEvent]) -> int:
        rows = [list(r) for r in edge_rows(events)]
        if rows:
            self.client.insert("edges", rows, column_names=["actor_id", "target_id", "channel", "event_type",
                                                            "timestamp", "latency_ms", "event_id"])
        return len(rows)


def store_from_env() -> Store:
    if os.environ.get("OBSERVATORY_CLICKHOUSE_URL"):
        return ClickHouseStore()
    return DuckDBStore()
