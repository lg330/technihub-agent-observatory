"""Public research export: an aggregated daily summary (for the AI Radar panel) and an anonymized
event dataset (JSONL, plus Parquet when pyarrow is installed).

What leaves the server:
- summary.json: counts and distributions only, no identifiers of any kind;
- index.json: the names of the daily files that exist (no content);
- dataset: one row per event with identifiers re-hashed under a salt that changes every export day
  (so rows link within a day, never across days or back to the raw database), timestamps
  truncated to the minute, and NO text payload and NO source reference. For the listener channel
  the target is a normalised route (observatory/core/pathmask.public_route), never the raw path,
  and no query parameter names or values are published.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import median
from typing import Iterable

from observatory.core.pathmask import public_route
from observatory.core.schema import BehavioralAlert, UnifiedEvent

PUBLIC_DIR = Path(os.environ.get("OBSERVATORY_PUBLIC_DIR", "data/public"))
MIN_GROUP = 5  # suppress any breakdown cell smaller than this (k-anonymity style)


def _export_salt(day: date) -> bytes:
    secret = os.environ.get("OBSERVATORY_RESEARCH_SALT")
    if not secret:
        raise RuntimeError("OBSERVATORY_RESEARCH_SALT is required for exports")
    return hmac.new(secret.encode(), f"export:{day.isoformat()}".encode(), hashlib.sha256).digest()


def _anon(token: str | None, salt: bytes) -> str | None:
    if not token:
        return None
    return "a_" + hmac.new(salt, token.encode(), hashlib.sha256).hexdigest()[:12]


def anonymized_rows(events: Iterable[UnifiedEvent], day: date) -> list[dict]:
    salt = _export_salt(day)
    rows = []
    for e in events:
        if e.event_type == "deletion":
            continue
        rows.append({
            "channel": e.channel,
            "event_type": e.event_type,
            "actor": _anon(e.actor_id, salt),
            # listener target = path: masked again and reduced to a normalised route (defence in depth)
            "target": _anon(e.target_id, salt) if e.channel != "listener" else public_route(e.target_id),
            "minute": e.timestamp.replace(second=0, microsecond=0).isoformat(),
            "latency_ms": e.latency_ms,
            "signals": (e.metadata_json or {}).get("signals", []),
        })
    rows.sort(key=lambda r: (r["minute"], row_key(r, salt)))   # deterministic order within each minute
    return rows


def row_key(r: dict, salt: bytes) -> str:
    """Sort key of one exported row (deterministic for a given day)."""
    msg = "|".join(str(r.get(k)) for k in ("channel", "event_type", "actor", "target", "latency_ms")).encode()
    return hmac.new(salt, b"order|" + msg, hashlib.sha256).hexdigest()



def _suppress(counter: Counter) -> dict:
    kept = {k: v for k, v in counter.items() if v >= MIN_GROUP}
    other = sum(v for v in counter.values() if v < MIN_GROUP)
    if other:
        kept["other"] = other
    return dict(sorted(kept.items(), key=lambda kv: -kv[1]))


def summary(events: list[UnifiedEvent], alerts: list[BehavioralAlert], day: date) -> dict:
    live = [e for e in events if e.event_type != "deletion"]
    signals = Counter(s for e in live for s in (e.metadata_json or {}).get("signals", []))
    probes = Counter(public_route((e.metadata_json or {}).get("path") or e.target_id)
                     for e in live if e.channel == "listener")
    lat = [e.latency_ms for e in live if e.channel == "bluesky" and e.latency_ms is not None]
    det = Counter(a.detector for a in alerts if a.score >= 0.6)
    return {
        "date": day.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "label": "Signals of likely automated behaviour on public networks. Patterns, not identities.",
        "events_by_channel": _suppress(Counter(e.channel for e in live)),
        "signals": _suppress(signals),
        "listener_probes_by_path": _suppress(probes),
        "fast_reply_median_ms": int(median(lat)) if len(lat) >= MIN_GROUP else None,
        "alerts_by_detector": _suppress(det),
        "distinct_actors": len({e.actor_id for e in live}) if len(live) >= MIN_GROUP else None,
        # How many distinct actors per channel showed signs of automation that day (a signal on one of their events,
        # or a detector alert of 0.6 or more): counts only, small cells suppressed.
        "likely_automated_actors_by_channel": _suppress(_automated_by_channel(live, alerts)),
    }


def _automated_by_channel(live: list[UnifiedEvent], alerts: list[BehavioralAlert]) -> Counter:
    flagged = {a_id for a in alerts if a.score >= 0.6 for a_id in a.actor_ids}
    seen: dict[str, set] = {}
    for e in live:
        if e.actor_id and (e.actor_id in flagged or (e.metadata_json or {}).get("signals")):
            seen.setdefault(e.channel, set()).add(e.actor_id)
    return Counter({ch: len(ids) for ch, ids in seen.items()})


DAILY_FILE = re.compile(r"^(summary|events)-(\d{4}-\d{2}-\d{2})\.(json|jsonl|parquet)$")


def write_index(out_dir: Path) -> dict:
    """index.json: which daily files exist, newest day first (the file server has no directory listing)."""
    days: dict[str, list[str]] = {}
    for p in out_dir.iterdir():
        m = DAILY_FILE.match(p.name)
        if m and p.is_file():
            days.setdefault(m.group(2), []).append(p.name)
    index = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "latest": "summary.json",
        "days": [{"date": d, "files": sorted(days[d])} for d in sorted(days, reverse=True)],
    }
    (out_dir / "index.json").write_text(json.dumps(index, indent=2))
    return index


def export_day(events: list[UnifiedEvent], alerts: list[BehavioralAlert], day: date, out_dir: Path = PUBLIC_DIR) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    s = summary(events, alerts, day)
    (out_dir / "summary.json").write_text(json.dumps(s, indent=2))
    (out_dir / f"summary-{day.isoformat()}.json").write_text(json.dumps(s, indent=2))
    rows = anonymized_rows(events, day)
    with open(out_dir / f"events-{day.isoformat()}.jsonl", "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")
    try:
        import pyarrow as pa  # type: ignore
        import pyarrow.parquet as pq  # type: ignore
        pq.write_table(pa.Table.from_pylist(rows), out_dir / f"events-{day.isoformat()}.parquet")
    except ImportError:
        pass
    write_index(out_dir)
    return s
