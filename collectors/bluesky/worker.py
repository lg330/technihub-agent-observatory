"""Bluesky Jetstream collector: public post stream -> heuristic filter -> sanitizer -> Redis stream.

- Reconnects with exponential backoff and jitter.
- Checkpoints the Jetstream cursor (time_us) to disk, and on restart resumes a few seconds
  earlier so nothing is missed (duplicates are harmless: event ids are stable per post).
- Forwards deletions of posts it captured, so deleted content is removed downstream.

Run: python -m collectors.bluesky.worker
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
from pathlib import Path
from urllib.parse import urlencode

from observatory.core.sanitizer import Pseudonymizer, Sanitizer
from observatory.core.sinks import sink_from_env

from .filters import POST_COLLECTION, CapturedIndex, FilterState, process_message

JETSTREAM = os.environ.get("BLUESKY_JETSTREAM_URL", "wss://jetstream2.us-east.bsky.network/subscribe")
STATE_DIR = Path(os.environ.get("OBSERVATORY_STATE_DIR", "data/state"))
CURSOR_FILE = STATE_DIR / "bluesky_cursor.txt"
CAPTURED_FILE = STATE_DIR / "bluesky_captured.json"
REWIND_US = 5_000_000  # resume 5 s before the checkpoint

log = logging.getLogger("observatory.bluesky")


def build_url(cursor: int | None) -> str:
    q = [("wantedCollections", POST_COLLECTION)]
    if cursor:
        q.append(("cursor", str(max(0, cursor - REWIND_US))))
    return JETSTREAM + "?" + urlencode(q)


def load_state() -> tuple[int | None, CapturedIndex]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    cursor = int(CURSOR_FILE.read_text().strip()) if CURSOR_FILE.exists() else None
    idx = CapturedIndex()
    if CAPTURED_FILE.exists():
        idx.items = json.loads(CAPTURED_FILE.read_text())
        idx.prune()
    return cursor, idx


def save_state(cursor: int | None, idx: CapturedIndex) -> None:
    if cursor:
        tmp = CURSOR_FILE.with_suffix(".tmp")
        tmp.write_text(str(cursor))
        tmp.replace(CURSOR_FILE)
    idx.prune()
    tmp = CAPTURED_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(idx.items))
    tmp.replace(CAPTURED_FILE)


def backoff(attempt: int) -> float:
    return min(60.0, 2 ** attempt) * (0.5 + random.random() / 2)


async def run() -> None:
    import websockets  # type: ignore

    sink = sink_from_env()
    sanitizer = Sanitizer(Pseudonymizer())
    cursor, captured = load_state()
    state = FilterState(captured=captured)
    attempt, last_save, seen, kept = 0, time.time(), 0, 0

    while True:
        url = build_url(cursor)
        try:
            async with websockets.connect(url, max_size=2 ** 21, ping_interval=20, ping_timeout=20) as ws:
                log.info("connected (cursor=%s)", cursor)
                attempt = 0
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    seen += 1
                    cursor = int(msg.get("time_us") or cursor or 0) or cursor
                    for event in process_message(msg, state, sanitizer):
                        sink.write(event)
                        kept += 1
                    if time.time() - last_save > 10:
                        save_state(cursor, state.captured)
                        log.info("seen=%d kept=%d captured_index=%d", seen, kept, len(state.captured.items))
                        last_save = time.time()
        except asyncio.CancelledError:
            save_state(cursor, state.captured)
            raise
        except Exception as exc:  # network errors, server restarts
            save_state(cursor, state.captured)
            wait = backoff(attempt)
            attempt += 1
            log.warning("disconnected: %s; reconnecting in %.1fs", exc, wait)
            await asyncio.sleep(wait)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run())


if __name__ == "__main__":
    main()
