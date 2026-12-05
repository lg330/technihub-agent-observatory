"""Where sanitized events go. Step 1 writes daily JSONL files; Step 3 adds the Redis stream."""
from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from .schema import UnifiedEvent


class EventSink(Protocol):
    def write(self, event: UnifiedEvent) -> None: ...


class JsonlSink:
    """Appends one JSON line per event to <dir>/events-YYYY-MM-DD.jsonl (UTC day). Thread-safe."""

    def __init__(self, directory: str | os.PathLike[str]):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def path_for(self, when: datetime | None = None) -> Path:
        day = (when or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        return self.dir / f"events-{day}.jsonl"

    def write(self, event: UnifiedEvent) -> None:
        line = event.to_json() + "\n"
        with self._lock:
            with open(self.path_for(event.observed_at), "a", encoding="utf-8") as fh:
                fh.write(line)


class MemorySink:
    """For tests."""

    def __init__(self) -> None:
        self.events: list[UnifiedEvent] = []

    def write(self, event: UnifiedEvent) -> None:
        self.events.append(event)


class RedisStreamSink:
    """Publishes to the shared stream (Step 3). Requires the `redis` package."""

    STREAM = "stream:agent_events"

    # The stream is a short buffer in front of the processor (which also trims processed entries).
    # 1,000,000 entries did not fit in Redis's 512 MB limit and stopped every writer on 5 Dec 2026.
    def __init__(self, url: str, maxlen: int = int(os.environ.get("OBSERVATORY_STREAM_MAXLEN", "200000"))):
        import redis  # type: ignore  # imported lazily: not needed for Step 1

        self._r = redis.Redis.from_url(url)
        self._maxlen = maxlen

    def write(self, event: UnifiedEvent) -> None:
        self._r.xadd(self.STREAM, {"event": event.to_json()}, maxlen=self._maxlen, approximate=True)


def sink_from_env() -> EventSink:
    url = os.environ.get("OBSERVATORY_REDIS_URL")
    if url:
        return RedisStreamSink(url)
    return JsonlSink(os.environ.get("OBSERVATORY_DATA_DIR", "data/events"))
