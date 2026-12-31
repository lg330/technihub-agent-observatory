from datetime import datetime, timezone

import pytest

from observatory.core.schema import UnifiedEvent
from processor.consumer import DEAD_LETTER, STREAM, StreamConsumer
from processor.stores import edge_rows


class FakeRedis:
    """Just enough of the Redis Streams API, with consumer-group pending lists."""

    def __init__(self):
        self.streams: dict[str, list] = {}
        self.groups: dict[str, dict] = {}
        self.n = 0

    def xgroup_create(self, stream, group, id="0", mkstream=False):
        if group in self.groups:
            raise Exception("BUSYGROUP Consumer Group name already exists")
        self.streams.setdefault(stream, [])
        self.groups[group] = {"last": 0, "pending": {}}

    def xadd(self, stream, fields, maxlen=None, approximate=True):
        self.n += 1
        eid = f"{self.n}-0"
        self.streams.setdefault(stream, []).append((eid, {k.encode(): (v.encode() if isinstance(v, str) else v) for k, v in fields.items()}))
        return eid

    def xreadgroup(self, group, consumer, streams, count=10, block=0):
        g = self.groups[group]
        (stream, _), = streams.items()
        new = [e for e in self.streams.get(stream, []) if int(e[0].split("-")[0]) > g["last"]][:count]
        for eid, _f in new:
            g["pending"][eid] = consumer
            g["last"] = int(eid.split("-")[0])
        return [[stream.encode(), new]] if new else []

    def xautoclaim(self, stream, group, consumer, min_idle, start, count=10):
        g = self.groups[group]
        claimed = [e for e in self.streams.get(stream, []) if e[0] in g["pending"] and g["pending"][e[0]] == "crashed"][:count]
        for eid, _ in claimed:
            g["pending"][eid] = consumer
        return ["0-0", claimed, []]

    def xack(self, stream, group, *ids):
        for i in ids:
            self.groups[group]["pending"].pop(i, None)
        return len(ids)

    @staticmethod
    def _n(eid):
        return int(eid.split("-")[0])

    def xpending(self, stream, group):
        p = self.groups[group]["pending"]
        if not p:
            return {"pending": 0, "min": None, "max": None, "consumers": []}
        ids = sorted(p, key=self._n)
        return {"pending": len(ids), "min": ids[0].encode(), "max": ids[-1].encode(), "consumers": []}

    def xinfo_groups(self, stream):
        return [{"name": name.encode(), "last-delivered-id": f"{g['last']}-0".encode()} for name, g in self.groups.items()]

    def xtrim(self, stream, maxlen=None, approximate=True, minid=None, limit=None):
        before = len(self.streams.get(stream, []))
        self.streams[stream] = [e for e in self.streams.get(stream, []) if self._n(e[0]) >= self._n(minid)]
        return before - len(self.streams[stream])


class FakeStore:
    def __init__(self, fail=False):
        self.events, self.deleted, self.edges, self.fail = [], [], [], fail

    def insert_events(self, events):
        if self.fail:
            raise RuntimeError("disk full")
        rows = [e for e in events if e.event_type != "deletion"]
        self.events.extend(rows)
        return len(rows)

    def apply_deletions(self, refs):
        if self.fail:
            raise RuntimeError("disk full")
        self.deleted.extend(refs)
        self.events = [e for e in self.events if e.source_ref not in refs]
        return len(refs)

    def insert_edges(self, events):
        rows = edge_rows(events)
        self.edges.extend(rows)
        return len(rows)


def ev(**kw):
    base = dict(channel="bluesky", event_type="reply", actor_id="did:plc:a", target_id="did:plc:b",
                timestamp=datetime(2026, 12, 4, tzinfo=timezone.utc), latency_ms=400, source_ref="at://did:plc:a/post/1")
    base.update(kw)
    return UnifiedEvent(**base)


def setup(store=None):
    r = FakeRedis()
    c = StreamConsumer(r, store or FakeStore(), consumer="w1", batch_size=100)
    c.ensure_group()
    c.ensure_group()  # second call must be harmless (BUSYGROUP)
    return r, c


def test_batch_stored_edges_built_and_acked():
    r, c = setup()
    for i in range(3):
        r.xadd(STREAM, {"event": ev(source_ref=f"at://x/{i}").to_json()})
    res = c.run_once()
    assert (res.read, res.stored, res.edges, res.acked, res.dead) == (3, 3, 3, 3, 0)
    assert r.groups["processor"]["pending"] == {}


def test_malformed_goes_to_dead_letter_and_does_not_block():
    r, c = setup()
    r.xadd(STREAM, {"event": "{broken"})
    r.xadd(STREAM, {"event": ev().to_json()})
    res = c.run_once()
    assert res.dead == 1 and res.stored == 1 and res.acked == 2
    assert len(r.streams[DEAD_LETTER]) == 1


def test_deletion_removes_original():
    store = FakeStore()
    r, c = setup(store)
    r.xadd(STREAM, {"event": ev(source_ref="at://did:plc:a/post/9").to_json()})
    c.run_once()
    r.xadd(STREAM, {"event": ev(event_type="deletion", target_id=None, source_ref="at://did:plc:a/post/9").to_json()})
    res = c.run_once()
    assert res.deleted == 1 and store.events == [] and res.edges == 0


def test_store_failure_leaves_batch_pending_for_retry():
    store = FakeStore(fail=True)
    r, c = setup(store)
    r.xadd(STREAM, {"event": ev().to_json()})
    res = c.run_once()
    assert res.errors and res.acked == 0
    assert list(r.groups["processor"]["pending"]) == ["1-0"]
    # simulate the worker crashing: another worker reclaims and succeeds
    r.groups["processor"]["pending"]["1-0"] = "crashed"
    c2 = StreamConsumer(r, FakeStore(), consumer="w2")
    res2 = c2.run_once()
    assert res2.stored == 1 and r.groups["processor"]["pending"] == {}


def test_trim_removes_processed_entries_but_keeps_pending():
    store = FakeStore(fail=True)
    r, c = setup(store)
    for i in range(3):
        r.xadd(STREAM, {"event": ev(source_ref=f"at://x/{i}").to_json()})
    c.run_once()                                   # store fails: all 3 stay pending
    assert c.trim_processed() == 0 and len(r.streams[STREAM]) == 3
    store.fail = False
    r.groups["processor"]["pending"] = {k: "crashed" for k in r.groups["processor"]["pending"]}
    c.run_once()                                   # reclaimed and stored
    r.xadd(STREAM, {"event": ev(source_ref="at://x/new").to_json()})   # not yet read
    c.trim_processed()
    assert [e[0] for e in r.streams[STREAM]] == ["3-0", "4-0"]  # last delivered and unread kept


def test_duckdb_store_if_available(tmp_path):
    pytest.importorskip("duckdb")
    from processor.stores import DuckDBStore
    s = DuckDBStore(str(tmp_path / "t.duckdb"))
    e = ev()
    assert s.insert_events([e, e]) == 2  # duplicate ignored by primary key
    assert s.con.execute("select count(*) from events").fetchone()[0] == 1
    s.apply_deletions([e.source_ref])
    assert s.con.execute("select count(*) from events").fetchone()[0] == 0


def test_unusable_database_exits_so_the_service_restarts():
    import pytest

    class FatalException(Exception):
        pass

    class DeadStore(FakeStore):
        def insert_events(self, events):
            raise FatalException("FATAL Error: database has been invalidated because of a previous fatal error")
    r, c = setup(DeadStore())
    r.xadd(STREAM, {"event": ev().to_json()})
    with pytest.raises(SystemExit):
        c.run_once()
    assert list(r.groups["processor"]["pending"]) == ["1-0"]    # the batch waits for the restarted service


def test_duckdb_store_deletes_in_one_pass_per_chunk_and_drops_old_indexes(monkeypatch):
    import sqlite3
    import sys
    import types
    from processor import stores

    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE events (event_id TEXT PRIMARY KEY, source_ref TEXT)")
    db.executemany("INSERT INTO events VALUES (?, ?)", [(f"e{i}", f"at://x/{i}") for i in range(1200)])
    seen = []

    class Con:                                   # stands in for DuckDB: records statements, runs the deletes
        def execute(self, sql, params=None):
            seen.append(sql)
            if sql.startswith("DELETE"):
                db.execute(sql, params)
            return self
    monkeypatch.setitem(sys.modules, "duckdb", types.SimpleNamespace(connect=lambda path: Con()))
    s = stores.DuckDBStore(path=":memory:")
    assert [q for q in seen if q.startswith("DROP INDEX")] == [f"DROP INDEX IF EXISTS {n}" for n in stores.OBSOLETE_INDEXES]
    seen.clear()
    assert s.apply_deletions([f"at://x/{i}" for i in range(1100)] + ["at://x/5"]) == 1101
    assert len(seen) == 3                        # 1,100 distinct references in chunks of 500
    assert db.execute("SELECT count(*) FROM events").fetchone()[0] == 100
