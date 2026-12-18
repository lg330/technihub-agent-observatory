import json
import random
from datetime import date, datetime, timezone

from observatory.core.schema import UnifiedEvent
from analytics.detectors import CadenceFingerprinter, CrossChannelResolver, RecursiveLoopDetector, SwarmDetector, run_all
from analytics.exporter import anonymized_rows, export_day, summary
from analytics.graph_builder import Edge

T0 = 1_796_000_000.0


def loop_edges(n=12, step=2.0, nodes=("a", "b")):
    out = []
    for i in range(n):
        u, v = nodes[i % len(nodes)], nodes[(i + 1) % len(nodes)]
        out.append(Edge(u, v, "bluesky", "reply", T0 + i * step, 400))
    return out


def human_edges(seed=1):
    rnd = random.Random(seed)
    t, out = T0, []
    for i in range(12):
        t += rnd.uniform(30, 3000)
        out.append(Edge("h1" if i % 2 else "h2", "h2" if i % 2 else "h1", "bluesky", "reply", t, None))
    return out


def test_loop_detected_for_regular_bots_not_for_people():
    alerts = RecursiveLoopDetector().run(loop_edges(), "1h")
    assert len(alerts) == 1 and alerts[0].actor_ids == ["a", "b"] and alerts[0].score > 0.4
    assert RecursiveLoopDetector().run(human_edges(), "24h") == []


def test_three_node_loop():
    alerts = RecursiveLoopDetector().run(loop_edges(n=15, nodes=("x", "y", "z")), "1h")
    assert any(a.evidence["cycle_length"] == 3 for a in alerts)


def test_cadence_cron_like_actor():
    edges = [Edge("cron", f"t{i}", "listener", "discovery_probe", T0 + i * 60.0) for i in range(30)]
    alerts = CadenceFingerprinter().run(edges + human_edges(), "24h")
    actors = {a.actor_ids[0] for a in alerts}
    assert "cron" in actors and "h1" not in actors and "h2" not in actors


def test_swarm_hub():
    edges = []
    for w in range(12):
        edges.append(Edge("hub", f"w{w}", "bluesky", "post", T0 + w, None))
        edges.append(Edge(f"w{w}", "hub", "bluesky", "reply", T0 + w + 1, 900))
    alerts = SwarmDetector().run(edges, "1h")
    assert alerts and alerts[0].actor_ids[0] == "hub" and alerts[0].evidence["responding_workers"] == 12
    assert SwarmDetector().run(human_edges(), "1h") == []


def ev(channel, actor, target=None, payload="", signals=(), et="post", lat=None, meta=None):
    md = {"signals": list(signals), **(meta or {})}
    return UnifiedEvent(channel=channel, event_type=et, actor_id=actor, target_id=target, latency_ms=lat,
                        timestamp=datetime(2026, 12, 4, 10, 15, 42, tzinfo=timezone.utc), payload_sanitized=payload, metadata_json=md)


def test_cross_channel_links_stay_internal():
    tok = "w_0123456789abcdef"
    events = [ev("bluesky", "did:plc:bot", payload=f"pay me at {tok}", signals=["wallet_address"]),
              ev("onchain_base", tok, "w_fedcba9876543210", et="micro_transfer", signals=["micro_transfer"])]
    links = CrossChannelResolver().run(events)
    assert links == [{"wallet_token": tok, "social_actors": ["did:plc:bot"], "onchain_events": 1}]


def test_export_has_no_identifiers_or_text(tmp_path, monkeypatch):
    monkeypatch.setenv("OBSERVATORY_RESEARCH_SALT", "r-0123456789abcdef")
    events = [ev("bluesky", f"did:plc:{i % 6}", "did:plc:z", payload="secret words", signals=["fast_reply"], et="reply", lat=500 + i)
              for i in range(20)]
    events += [ev("listener", "ip_abc", "/.well-known/agent.json", et="discovery_probe", meta={"path": "/.well-known/agent.json"}) for _ in range(6)]
    alerts = run_all(loop_edges(), "1h")
    s = export_day(events, alerts, date(2026, 12, 4), tmp_path)
    dump = (tmp_path / "summary.json").read_text() + (tmp_path / "events-2026-12-04.jsonl").read_text()
    for forbidden in ("did:plc", "ip_abc", "secret words"):
        assert forbidden not in dump
    assert s["signals"]["fast_reply"] == 20 and s["fast_reply_median_ms"] is not None
    row = json.loads((tmp_path / "events-2026-12-04.jsonl").read_text().splitlines()[0])
    assert row["minute"].endswith(":15:00+00:00") and row["actor"].startswith("a_")


def test_export_ids_rotate_daily(monkeypatch):
    monkeypatch.setenv("OBSERVATORY_RESEARCH_SALT", "r-0123456789abcdef")
    e = [ev("bluesky", "did:plc:same")]
    assert anonymized_rows(e, date(2026, 12, 4))[0]["actor"] != anonymized_rows(e, date(2026, 12, 5))[0]["actor"]


def test_small_groups_suppressed(monkeypatch):
    monkeypatch.setenv("OBSERVATORY_RESEARCH_SALT", "r-0123456789abcdef")
    s = summary([ev("bluesky", "did:plc:1", signals=["self_declared_ai"])], [], date(2026, 12, 4))
    assert s["signals"] == {"other": 1} and s["distinct_actors"] is None


def test_periodicity_short_series_and_long_window():
    import numpy as np
    from analytics import detectors as d
    cls = [getattr(d, n) for n in dir(d) if hasattr(getattr(d, n), "periodicity")][0]
    assert cls.periodicity([0, 1, 2, 3, 4.5]) == 0.0          # used to raise on an empty lag range
    assert cls.periodicity([0, 1, 2, 3, 4, 5]) == 0.0
    assert cls.periodicity(list(np.arange(0, 600, 30.0))) > 0.9
    assert cls.periodicity(list(np.arange(0, 7 * 86400, 60.0))) > 0.9   # a week of minute-ly activity stays fast


class _FakeCon:
    def __init__(self, rows=()):
        self.rows, self.sql = list(rows), []

    def execute(self, sql, params=None):
        self.sql.append(sql)
        return self

    def executemany(self, sql, rows):
        self.sql.append(sql)

    def fetchall(self):
        return list(self.rows)


def test_fetch_edges_keeps_the_newest_edges_oldest_first():
    from analytics.graph_builder import fetch_edges
    con = _FakeCon([("a", "b", "bluesky", "reply", T0 + 9, 1), ("b", "a", "bluesky", "reply", T0 + 5, 2)])  # newest first
    edges = fetch_edges(con, "24h", limit=2)
    assert 'ORDER BY "timestamp" DESC LIMIT 2' in con.sql[-1]
    assert [e.ts for e in edges] == [T0 + 5, T0 + 9]
    con2 = _FakeCon()
    fetch_edges(con2, "1h")
    assert "LIMIT" not in con2.sql[-1]


def test_hourly_job_runs_internal_exports_and_cleanup_before_heavy_steps(monkeypatch, tmp_path):
    import analytics.run as run
    import analytics.wallet_activity as wa
    order = []
    monkeypatch.setattr(wa, "export_wallet_activity", lambda con: order.append("wallet"))
    monkeypatch.setattr(wa, "export_automated_wallets", lambda con: order.append("automated"))

    def heavy(*a, **k):
        order.append("fetch")
        raise MemoryError("too big")
    monkeypatch.setattr(run, "fetch_edges", heavy)

    class Store:
        con = _FakeCon()

        def purge_older_than(self, days):
            order.append("purge")
    try:
        run.run_once(Store())
    except MemoryError:
        pass
    assert order == ["wallet", "automated", "purge", "fetch"]
