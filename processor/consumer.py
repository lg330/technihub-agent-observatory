"""Batch consumer for stream:agent_events (Redis Streams consumer group).

Guarantees:
- An entry is acknowledged (XACK) only after its batch is safely written, so a crash means a
  retry, never a loss. Entries left pending by a crashed worker are reclaimed (XAUTOCLAIM).
- Events are validated against the Unified Event Schema. Anything malformed goes to a
  dead-letter stream instead of blocking the pipeline.
- DELETION events remove the original content (matched by source_ref) before anything else.

Run: python -m processor.consumer
"""
from __future__ import annotations

import json
import logging
import os
import signal
import socket
from dataclasses import dataclass, field

from pydantic import ValidationError

from observatory.core.schema import UnifiedEvent

STREAM = "stream:agent_events"
DEAD_LETTER = "stream:agent_events:dead"
GROUP = "processor"

log = logging.getLogger("observatory.processor")


@dataclass
class BatchResult:
    read: int = 0
    stored: int = 0
    deleted: int = 0
    edges: int = 0
    dead: int = 0
    acked: int = 0
    errors: list[str] = field(default_factory=list)


def _store_unusable(exc: Exception) -> bool:
    """True when the database refuses all further work until it is reopened (DuckDB invalidates itself
    after a fatal error, for example a failed checkpoint)."""
    return type(exc).__name__ == "FatalException" or "database has been invalidated" in str(exc)


def _decode(v):
    return v.decode() if isinstance(v, (bytes, bytearray)) else v


class StreamConsumer:
    def __init__(self, redis_client, store, group: str = GROUP, consumer: str | None = None,
                 batch_size: int = 500, block_ms: int = 5000, reclaim_idle_ms: int = 60_000):
        self.r = redis_client
        self.store = store
        self.group = group
        self.consumer = consumer or f"{socket.gethostname()}-{os.getpid()}"
        self.batch_size = batch_size
        self.block_ms = block_ms
        self.reclaim_idle_ms = reclaim_idle_ms
        self._stop = False

    def ensure_group(self) -> None:
        try:
            self.r.xgroup_create(STREAM, self.group, id="0", mkstream=True)
        except Exception as exc:  # BUSYGROUP: already exists
            if "BUSYGROUP" not in str(exc):
                raise

    def _reclaim(self) -> list:
        try:
            res = self.r.xautoclaim(STREAM, self.group, self.consumer, self.reclaim_idle_ms, "0-0", count=self.batch_size)
        except Exception as exc:
            log.warning("xautoclaim failed: %s", exc)
            return []
        return res[1] if res and len(res) > 1 else []

    def _read(self) -> list:
        res = self.r.xreadgroup(self.group, self.consumer, {STREAM: ">"}, count=self.batch_size, block=self.block_ms)
        entries = []
        for _stream, items in res or []:
            entries.extend(items)
        return entries

    def process(self, entries: list) -> BatchResult:
        out = BatchResult(read=len(entries))
        if not entries:
            return out
        valid: list[UnifiedEvent] = []
        ids, dead_ids = [], []
        for entry_id, fields in entries:
            entry_id = _decode(entry_id)
            raw = {_decode(k): _decode(v) for k, v in (fields or {}).items()}.get("event")
            try:
                valid.append(UnifiedEvent.model_validate_json(raw or ""))
                ids.append(entry_id)
            except (ValidationError, ValueError, TypeError) as exc:
                self.r.xadd(DEAD_LETTER, {"entry_id": entry_id, "error": str(exc)[:500], "raw": (raw or "")[:4000]},
                            maxlen=100_000, approximate=True)
                dead_ids.append(entry_id)
        deletions = [e.source_ref for e in valid if e.event_type == "deletion" and e.source_ref]
        try:
            out.deleted = self.store.apply_deletions(deletions)
            out.stored = self.store.insert_events(valid)
            out.edges = self.store.insert_edges(valid)
        except Exception as exc:  # leave entries pending; they will be retried/reclaimed
            out.errors.append(str(exc))
            log.exception("store write failed; batch left pending")
            if _store_unusable(exc):  # only a fresh connection recovers: exit, the container restarts
                log.critical("store must be reopened; exiting so the service restarts")
                raise SystemExit(3)
            if dead_ids:
                self.r.xack(STREAM, self.group, *dead_ids)
                out.acked = len(dead_ids)
            out.dead = len(dead_ids)
            return out
        to_ack = ids + dead_ids
        if to_ack:
            self.r.xack(STREAM, self.group, *to_ack)
        out.acked, out.dead = len(to_ack), len(dead_ids)
        return out

    def run_once(self) -> BatchResult:
        entries = self._reclaim() or self._read()
        return self.process(entries)

    def trim_processed(self) -> int:
        """Removes stream entries this group has already processed. The stream is only a buffer: the
        processed events are kept in the store. Without this, Redis (noeviction) fills up and refuses
        every write, which stops the collectors and this consumer. Keeps anything still pending."""
        try:
            summary = self.r.xpending(STREAM, self.group) or {}
            keep_from = _decode(summary.get("min")) if summary.get("pending") else None
            if keep_from is None:
                for g in self.r.xinfo_groups(STREAM) or []:
                    g = {_decode(k): v for k, v in g.items()}
                    if _decode(g.get("name")) == self.group:
                        keep_from = _decode(g.get("last-delivered-id"))
            if not keep_from or keep_from == "0-0":
                return 0
            return int(self.r.xtrim(STREAM, minid=keep_from, approximate=True) or 0)
        except Exception as exc:
            log.warning("stream trim failed: %s", exc)
            return 0

    def run_forever(self, periodic=None, every_s: int = 3600, trim_every_s: int = 60) -> None:
        """periodic: optional job run every `every_s` seconds in this process (DuckDB allows one writer)."""
        self.ensure_group()
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "_stop", True))
        signal.signal(signal.SIGINT, lambda *_: setattr(self, "_stop", True))
        import time as _time
        next_job = _time.time() + 60
        next_trim = _time.time() + trim_every_s
        while not self._stop:
            if _time.time() >= next_trim:
                self.trim_processed()
                next_trim = _time.time() + trim_every_s
            if periodic and _time.time() >= next_job:
                try:
                    periodic()
                except Exception:
                    log.exception("periodic job failed")
                next_job = _time.time() + every_s
                self.trim_processed()
            res = self.run_once()
            if res.read:
                log.info("batch read=%d stored=%d deleted=%d edges=%d dead=%d acked=%d",
                         res.read, res.stored, res.deleted, res.edges, res.dead, res.acked)


def main() -> None:
    import redis  # type: ignore

    from processor.stores import store_from_env

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = redis.Redis.from_url(os.environ.get("OBSERVATORY_REDIS_URL", "redis://localhost:6379/0"))
    store = store_from_env()
    periodic = None
    if os.environ.get("OBSERVATORY_ANALYTICS", "1") == "1" and hasattr(store, "con"):
        from analytics.run import run_once as analytics_once
        periodic = lambda: analytics_once(store)  # noqa: E731
    StreamConsumer(client, store).run_forever(periodic=periodic)


if __name__ == "__main__":
    main()
