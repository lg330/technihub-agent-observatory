"""Hourly job: detectors over 1h/24h/7d windows -> behavioral_alerts; daily export and retention.

In production this runs inside the stream processor every hour (DuckDB allows one writing
process). Manual run with the processor stopped: python -m analytics.run --once
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from observatory.core.schema import UnifiedEvent

from .detectors import CrossChannelResolver, run_all
from .exporter import PUBLIC_DIR, export_day
from .graph_builder import WINDOWS, fetch_edges

RETENTION_DAYS = int(os.environ.get("OBSERVATORY_RETENTION_DAYS", "30"))
INTERNAL_DIR = Path(os.environ.get("OBSERVATORY_INTERNAL_DIR", "data/internal"))
log = logging.getLogger("observatory.analytics")


def _events_for_day(con, day) -> list[UnifiedEvent]:
    rows = con.execute(
        "SELECT event_id, schema_version, channel, event_type, actor_id, target_id, \"timestamp\", observed_at, "
        "latency_ms, payload_sanitized, redactions, source_ref, metadata_json FROM events "
        "WHERE CAST(\"timestamp\" AS DATE) = ?", [day]).fetchall()
    cols = ["event_id", "schema_version", "channel", "event_type", "actor_id", "target_id", "timestamp",
            "observed_at", "latency_ms", "payload_sanitized", "redactions", "source_ref", "metadata_json"]
    out = []
    for r in rows:
        d = dict(zip(cols, r))
        d["metadata_json"] = json.loads(d["metadata_json"]) if isinstance(d["metadata_json"], str) else (d["metadata_json"] or {})
        out.append(UnifiedEvent(**d))
    return out


def run_once(store) -> dict:
    con = store.con
    now = datetime.now(timezone.utc)
    alerts = []
    for window in WINDOWS:
        alerts.extend(run_all(fetch_edges(con, window, now), window))
    if alerts:
        con.executemany("INSERT INTO behavioral_alerts VALUES (?,?,?,?,?,?,?,?)",
                        [(a.alert_id, a.detector, a.window, a.actor_ids, a.score, a.label, json.dumps(a.evidence), a.created_at)
                         for a in alerts])
    today = now.date()
    events = _events_for_day(con, today)
    INTERNAL_DIR.mkdir(parents=True, exist_ok=True)
    (INTERNAL_DIR / "entity_clusters.json").write_text(json.dumps(CrossChannelResolver().run(events)))  # never published
    summary = export_day(events, [a for a in alerts if a.window == "24h"], today, PUBLIC_DIR)
    store.purge_older_than(RETENTION_DAYS)
    con.execute(f"DELETE FROM behavioral_alerts WHERE created_at < now() - INTERVAL {RETENTION_DAYS} DAY")
    log.info("alerts=%d events_today=%d", len(alerts), len(events))
    return summary


def main() -> None:
    from processor.stores import DuckDBStore

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    while True:
        store = DuckDBStore()
        try:
            run_once(store)
        except Exception:
            log.exception("analytics run failed")
        finally:
            store.con.close()
        if args.once:
            break
        time.sleep(3600)


if __name__ == "__main__":
    main()
