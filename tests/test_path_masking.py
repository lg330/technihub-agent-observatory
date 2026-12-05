"""Paths and query strings are masked when recorded and again when exported (synthetic data only)."""
import importlib.util
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from analytics.exporter import anonymized_rows, export_day, summary
from observatory.core.pathmask import mask_path, public_route, query_names
from observatory.core.sanitizer import Pseudonymizer
from observatory.core.schema import UnifiedEvent
from observatory.core.sinks import MemorySink
from observatory.listener.core import PRIVACY_TXT, IncomingRequest, ListenerNode

ROOT = Path(__file__).resolve().parents[1]
P = Pseudonymizer(master_salt="test-master-salt-0123456789", research_salt="test-research-salt-0123456789")

EMAIL = "jane.doe@example.org"
PHONE = "971501234567"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"
TOKEN = "Zx9AbCdEfGhIjKlMnOpQrStUv12"
HEX = "deadbeef0123456789abcdef"
UUID = "550e8400-e29b-41d4-a716-446655440000"
SECRETS = (EMAIL, PHONE, JWT, TOKEN, HEX, UUID, "jane.doe", "1234567")

PROBES = [
    f"/u/{EMAIL}",
    "/u/jane.doe%40example.org",               # percent-encoded email
    "/u/jane.doe%2540example.org",             # double-encoded email
    f"/call/{PHONE}",
    "/call/+971%2050%20123%204567",            # phone with encoded spaces
    f"/t/{JWT}",
    f"/t/{TOKEN}",
    f"/t/{HEX}",
    f"/t/{UUID}",
    f"/x?{EMAIL}",                             # bare query, no "="
    f"/x?{PHONE}",
    f"/x?{EMAIL}=1&{PHONE}=2",                 # personal data in query NAMES
    f"/x?mail={EMAIL}&tel={PHONE}",            # ... and in values
    "/x?q%40=1&" + "%40".join(["jane.doe", "example.org"]) + "=v",
]


def node():
    sink = MemorySink()
    return ListenerNode(sink, P), sink


def get(n, url):
    return n.handle(IncomingRequest(method="GET", url=url, client_ip="192.0.2.5", headers={}))


def stored(sink):
    return "\n".join(e.to_json() for e in sink.events)


# ---- record time ----------------------------------------------------------------------------------
@pytest.mark.parametrize("url", PROBES)
def test_personal_data_in_path_or_query_never_stored(url):
    n, sink = node()
    get(n, url)
    dump = stored(sink)
    for s in SECRETS:
        assert s not in dump, (url, s)
    assert "%40" not in dump and "%2540" not in dump


def test_masked_placeholders_are_recorded():
    n, sink = node()
    for url in (f"/u/{EMAIL}/profile", f"/call/{PHONE}", f"/t/{TOKEN}", f"/x?{EMAIL}", f"/x?{EMAIL}=1&page=2"):
        get(n, url)
    ev = sink.events
    assert ev[0].target_id == ev[0].metadata_json["path"] == "/u/{email}/profile"
    assert ev[1].target_id == "/call/{n}" and ev[2].target_id == "/t/{token}"
    assert ev[3].metadata_json["query_keys"] == ["{bare}"]
    assert ev[4].metadata_json["query_keys"] == ["page", "{email}"]


def test_long_paths_and_many_query_names_are_capped():
    n, sink = node()
    get(n, "/" + "abc/" * 200 + "?" + "&".join(f"{'k' * 60}{i}=1" for i in range(50)))
    meta = sink.events[0].metadata_json
    assert len(meta["path"]) <= 200 and len(sink.events[0].target_id) <= 200
    assert len(meta["query_keys"]) <= 20 and all(len(k) <= 40 for k in meta["query_keys"])


def test_ordinary_paths_and_query_names_kept_and_routing_unchanged():
    n, sink = node()
    assert get(n, "/.well-known/oauth-authorization-server").status == 404
    assert get(n, "/llms.txt").status == 200
    get(n, "/wp-login.php?user=admin&token=abc123secret")
    assert [e.target_id for e in sink.events] == ["/.well-known/oauth-authorization-server", "/llms.txt", "/wp-login.php"]
    assert sink.events[0].event_type == "discovery_probe"
    assert sink.events[2].metadata_json["query_keys"] == ["token", "user"]


def test_mask_helpers():
    assert mask_path("/data/events-2026-12-05.jsonl") == "/data/events-2026-12-05.jsonl"   # dates are kept
    assert mask_path("/a/b%2Fc") == "/a/b%2Fc"
    assert mask_path("/x/%0Aevil") == "/x/evil"
    assert query_names("") == [] and query_names("&&") == []
    assert query_names(f"{EMAIL}&{PHONE}") == ["{bare}"]


# ---- route normalisation --------------------------------------------------------------------------
@pytest.mark.parametrize("path, route", [
    ("/", "/"), ("/mcp", "/mcp"), ("/MCP/", "/mcp"), ("/mcp/sse", "/mcp/*"), ("/llms.txt", "/llms.txt"),
    ("/.well-known/agent-card.json", "/.well-known/agent-card.json"),
    ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource"),
    ("/.well-known/something-private", "/.well-known/{other}"),
    ("/.well-known/agent.json/extra", "/.well-known/{other}"),
    ("/data/events-2026-12-05.jsonl", "/data/*"), ("/via/kaggle", "/via/kaggle"), ("/via/unknown", "/via/{other}"),
    ("/wp-login.php", "/wp-login.php"), ("/wp-admin/setup.php", "/wp-admin/*"),
    (f"/u/{EMAIL}", "/{other}"), ("/some/random/page", "/{other}"), (None, "/{other}"), ("", "/{other}"),
])
def test_public_route(path, route):
    assert public_route(path) == route
    assert public_route(route) == route   # idempotent


# ---- export time ----------------------------------------------------------------------------------
def legacy_event(path, minute=0):
    """An event as an older listener stored it: raw path in target and metadata."""
    return UnifiedEvent(channel="listener", event_type="http_request", actor_id="ip_x", target_id=path,
                        timestamp=datetime(2026, 12, 4, 10, minute, tzinfo=timezone.utc),
                        metadata_json={"path": path, "query_keys": [EMAIL]})


def test_export_masks_and_normalises_legacy_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("OBSERVATORY_RESEARCH_SALT", "r-0123456789abcdef")
    raw = [f"/u/{EMAIL}", "/u/jane.doe%40example.org", f"/call/{PHONE}", f"/t/{JWT}", "/" + "z" * 250, "/mcp", "/llms.txt"]
    events = [legacy_event(p, i) for p in raw for i in range(5)]
    rows = anonymized_rows(events, date(2026, 12, 4))
    assert {r["target"] for r in rows} == {"/{other}", "/mcp", "/llms.txt"}
    s = export_day(events, [], date(2026, 12, 4), tmp_path)
    assert s["listener_probes_by_path"] == {"/{other}": 25, "/mcp": 5, "/llms.txt": 5}
    dump = "".join(p.read_text() for p in tmp_path.iterdir() if p.suffix in (".json", ".jsonl"))
    for secret in SECRETS + ("query_keys", "%40"):
        assert secret not in dump


def test_summary_tolerates_missing_path(monkeypatch):
    e = UnifiedEvent(channel="listener", event_type="http_request", actor_id="ip_x", target_id=None,
                     timestamp=datetime(2026, 12, 4, tzinfo=timezone.utc), metadata_json={})
    assert summary([e] * 5, [], date(2026, 12, 4))["listener_probes_by_path"] == {"/{other}": 5}


def test_public_texts_describe_what_is_published():
    assert "normalised route" in PRIVACY_TXT and "never published" in PRIVACY_TXT
    privacy_doc = (ROOT / "docs" / "PRIVACY.md").read_text()
    assert "## What is published" in privacy_doc and "remask_public_exports.py" in privacy_doc
    from observatory import discovery
    assert "never the raw" in discovery.EVENT_COLUMNS["target"]
    assert "normalised routes" in discovery.dataset_card("2026-12-01", "2026-12-02", 2, "jsonl")


# ---- remask script --------------------------------------------------------------------------------
def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def legacy_folder(path: Path) -> Path:
    path.mkdir()
    rows = [{"channel": "listener", "event_type": "http_request", "actor": "a_1", "target": t,
             "minute": "2026-12-04T10:00:00+00:00", "latency_ms": None, "signals": []}
            for t in (f"/u/{EMAIL}", f"/x/{PHONE}", "/llms.txt", None)]
    rows.append({"channel": "bluesky", "event_type": "reply", "actor": "a_2", "target": "a_3",
                 "minute": "2026-12-04T10:00:00+00:00", "latency_ms": 900, "signals": ["fast_reply"]})
    (path / "events-2026-12-04.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    summary_ = {"date": "2026-12-04", "listener_probes_by_path": {f"/u/{EMAIL}": 7, "/llms.txt": 6, "/mcp/x": 5, "other": 3}}
    for name in ("summary.json", "summary-2026-12-04.json"):
        (path / name).write_text(json.dumps(summary_, indent=2))
    clean = {"channel": "listener", "event_type": "discovery_probe", "actor": "a_4", "target": "/mcp",
             "minute": "2026-12-03T10:00:00+00:00", "latency_ms": None, "signals": []}
    (path / "events-2026-12-03.jsonl").write_text(json.dumps(clean) + "\n")
    (path / "index.json").write_text("{}")
    (path / "notes.txt").write_text(EMAIL)
    return path


def test_remask_dry_run_changes_nothing_and_prints_no_values(tmp_path):
    mod = load_script("remask_public_exports")
    folder = legacy_folder(tmp_path / "public")
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    lines = []
    report = mod.run(folder, apply=False, out=lines.append)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    assert report["changed"] == {"events-2026-12-04.jsonl": 3, "summary.json": 2, "summary-2026-12-04.json": 2}
    assert "events-2026-12-03.jsonl" in report["unchanged"] and "notes.txt" not in str(report)
    printed = "\n".join(lines)
    assert "Dry run" in printed and "--apply" in printed and EMAIL not in printed and PHONE not in printed


def test_remask_apply_rewrites_atomically_and_is_idempotent(tmp_path):
    mod = load_script("remask_public_exports")
    folder = legacy_folder(tmp_path / "public")
    (folder / "events-2026-12-04.jsonl").chmod(0o644)
    mod.run(folder, apply=True, out=lambda s: None)
    rows = [json.loads(line) for line in (folder / "events-2026-12-04.jsonl").read_text().splitlines()]
    assert [r["target"] for r in rows] == ["/{other}", "/{other}", "/llms.txt", "/{other}", "a_3"]
    assert rows[-1]["latency_ms"] == 900 and rows[-1]["signals"] == ["fast_reply"]
    s = json.loads((folder / "summary-2026-12-04.json").read_text())
    assert s["listener_probes_by_path"] == {"/{other}": 7, "/llms.txt": 6, "/mcp/*": 5, "other": 3}
    assert s["date"] == "2026-12-04"
    assert (folder / "events-2026-12-04.jsonl").stat().st_mode & 0o777 == 0o644
    assert not [p for p in folder.iterdir() if p.name.endswith(".tmp")]
    dump = "".join((folder / n).read_text() for n in ("events-2026-12-04.jsonl", "summary.json", "summary-2026-12-04.json"))
    assert EMAIL not in dump and PHONE not in dump
    assert mod.run(folder, apply=True, out=lambda s: None)["changed"] == {}
    # the cleaned folder is accepted by the dataset builder; the legacy one is refused
    build = load_script("export_dataset").build
    assert build(folder, tmp_path / "out", today=date(2026, 12, 5))["first_day"] == "2026-12-04"
    with pytest.raises(ValueError, match="remask_public_exports"):
        build(legacy_folder(tmp_path / "legacy"), tmp_path / "out2", today=date(2026, 12, 5))


def test_remask_parquet_or_skip(tmp_path):
    mod = load_script("remask_public_exports")
    folder = tmp_path / "public"
    folder.mkdir()
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        (folder / "events-2026-12-04.parquet").write_bytes(b"PAR1 synthetic placeholder")
        try:
            import duckdb  # noqa: F401
            pytest.skip("duckdb without pyarrow: covered in deployment")
        except ImportError:
            report = mod.run(folder, apply=True, out=lambda s: None)
            assert report["skipped"] == ["events-2026-12-04.parquet"]
            return
    rows = [{"channel": "listener", "target": f"/u/{EMAIL}"}, {"channel": "listener", "target": "/mcp"}]
    pq.write_table(pa.Table.from_pylist(rows), folder / "events-2026-12-04.parquet")
    assert mod.run(folder, apply=False, out=lambda s: None)["changed"] == {"events-2026-12-04.parquet": 1}
    mod.run(folder, apply=True, out=lambda s: None)
    assert pq.read_table(folder / "events-2026-12-04.parquet").to_pydict()["target"] == ["/{other}", "/mcp"]
