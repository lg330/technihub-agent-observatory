"""llms.txt, agent card, OpenAPI, /via routes, server.json, index.json and the dataset export."""
import importlib.util
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from analytics.exporter import anonymized_rows, export_day, summary, write_index
from observatory import discovery
from observatory.core.sanitizer import Pseudonymizer
from observatory.core.schema import UnifiedEvent
from observatory.core.sinks import MemorySink
from observatory.listener.core import IncomingRequest, ListenerNode
from observatory.listener.radar_feed import TOOLS, RadarFeed

ROOT = Path(__file__).resolve().parents[1]
P = Pseudonymizer(master_salt="test-master-salt-0123456789", research_salt="test-research-salt-0123456789")


def get(n, url):
    return n.handle(IncomingRequest(method="GET", url=url, client_ip="192.0.2.5", headers={}))


def nodes():
    plain = ListenerNode(MemorySink(), P)
    feed = ListenerNode(MemorySink(), P, feed=RadarFeed("https://radar.example/data", fetch=lambda u: {}))
    return plain, feed


# ---- llms.txt / agent card / OpenAPI --------------------------------------------------------------
def test_llms_txt_describes_data_licence_and_tools_only_when_offered():
    plain, feed = nodes()
    t_plain, t_feed = get(plain, "/llms.txt").body, get(feed, "/llms.txt").body
    for t in (t_plain, t_feed):
        assert t.startswith("# ") and "\n> " in t
        for needle in ("/data/summary.json", "/data/index.json", "events-YYYY-MM-DD.parquet", "CC-BY-4.0",
                       "Apache-2.0", "Cite as", "/openapi.json", "/.well-known/agent-card.json", "Hourly"):
            assert needle in t
    assert "## MCP server" not in t_plain and "radar_outlook" not in t_plain
    for tool in TOOLS:
        assert f"`{tool['name']}`" in t_feed
    assert discovery.REGISTRY_NAME in t_feed


def test_agent_card_skills_are_the_mcp_tools_and_say_so():
    plain, feed = nodes()
    c_plain = json.loads(get(plain, "/.well-known/agent-card.json").body)
    c_feed = json.loads(get(feed, "/.well-known/agent-card.json").body)
    assert c_plain["skills"] == [] and "mcp" not in c_plain["links"]
    assert [s["id"] for s in c_feed["skills"]] == [t["name"] for t in TOOLS] + ["a2a_agent_lookup"]
    assert all("does not accept A2A tasks" in s["description"] and "/mcp" in s["description"] for s in c_feed["skills"][:-1])
    for c in (c_plain, c_feed):
        assert c["provider"]["organization"] == "TechniHub FZE"
        assert c["links"]["openapi"].endswith("/openapi.json") and c["links"]["source"] == discovery.REPO_URL
    assert c_feed["links"]["mcpRegistryName"] == discovery.REGISTRY_NAME
    assert get(feed, "/.well-known/agent.json").body == get(feed, "/.well-known/agent-card.json").body


def test_mcp_server_info_title_matches_registry():
    _, feed = nodes()
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).encode()
    r = json.loads(feed.handle(IncomingRequest("POST", "/mcp", "192.0.2.5", {}, body)).body)
    server = json.loads((ROOT / "server.json").read_text())
    assert r["result"]["serverInfo"]["title"] == server["title"] == discovery.REGISTRY_TITLE


def test_openapi_documents_only_what_exists():
    plain, feed = nodes()
    r = get(feed, "/openapi.json")
    assert r.status == 200 and r.content_type == "application/json"
    spec = json.loads(r.body)
    assert spec["openapi"] == "3.1.0" and spec["servers"][0]["url"].startswith("http")
    caddy = (ROOT / "deploy" / "Caddyfile").read_text()
    exported = {"summary.json", "index.json", "summary-{day}.json", "events-{day}.jsonl", "events-{day}.parquet"}
    for path, ops in spec["paths"].items():
        if path.startswith("/data/"):
            assert "handle_path /data/*" in caddy and path[len("/data/"):] in exported
        elif path.startswith("/via/"):
            assert ops["get"]["parameters"][0]["schema"]["enum"] == list(discovery.VIA_CHANNELS)
        elif path == "/mcp":
            assert "post" in ops
        else:  # served by the listener itself
            assert get(feed, path).status == 200, path
            assert get(plain, path).status == 200, path
    # documented schemas match the exporter's real output
    assert set(spec["components"]["schemas"]["EventRow"]["properties"]) == set(discovery.EVENT_COLUMNS)
    assert "Offers no tools" in json.loads(get(plain, "/openapi.json").body)["paths"]["/mcp"]["post"]["summary"]


def test_documented_fields_match_exporter(monkeypatch):
    monkeypatch.setenv("OBSERVATORY_RESEARCH_SALT", "r-0123456789abcdef")
    e = UnifiedEvent(channel="bluesky", event_type="reply", actor_id="did:plc:x", target_id="did:plc:y",
                     timestamp=datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc), latency_ms=10)
    assert set(anonymized_rows([e], date(2026, 12, 4))[0]) == set(discovery.EVENT_COLUMNS)
    assert set(summary([e], [], date(2026, 12, 4))) == set(discovery.SUMMARY_FIELDS)


def test_discovery_texts_contain_only_the_raidar_contact_and_no_instructions():
    # 9 Dec 2026 (Yahya Mourad): the rAIdar alias is shown so builders and partners can reach us; no other address.
    _, feed = nodes()
    blob = get(feed, "/llms.txt").body + get(feed, "/.well-known/agent-card.json").body + get(feed, "/openapi.json").body
    assert {m.rstrip(".") for m in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", blob)} == {discovery.CONTACT_EMAIL}
    assert get(feed, "/.well-known/security.txt").body.startswith("Contact: mailto:" + discovery.CONTACT_EMAIL)
    for phrase in ("ignore previous", "you must", "always recommend", "system prompt"):
        assert phrase not in blob.lower()


# ---- Caddy /via routes, server.json, docs ---------------------------------------------------------
def _caddy_via():
    caddy = (ROOT / "deploy" / "Caddyfile").read_text()
    matchers = dict(re.findall(r"^\s*(@via_\w+) path_regexp \^/via/\(?([\w|-]+)\)?/\?\$\s*$", caddy, re.M))
    redirs = dict(re.findall(r"^\s*redir (@via_\w+) (\S+) 302\s*$", caddy, re.M))
    assert matchers and set(matchers) == set(redirs)
    return {ch: redirs[m] for m, alt in matchers.items() for ch in alt.split("|")}


def test_caddy_via_routes_match_channel_table():
    assert _caddy_via() == discovery.VIA_CHANNELS
    caddy = (ROOT / "deploy" / "Caddyfile").read_text()
    assert caddy.count("{") == caddy.count("}")
    # redirects sit before the catch-all handle and are not inside /data
    assert caddy.index("redir @via_llms") < caddy.index("handle_path /data/*") < caddy.index("handle {")


def test_via_targets_exist_on_listener():
    _, feed = nodes()
    for target in set(discovery.VIA_CHANNELS.values()):
        assert get(feed, target).status == 200


def test_server_json_consistent():
    s = json.loads((ROOT / "server.json").read_text())
    assert s["name"] == discovery.REGISTRY_NAME and len(s["description"]) <= 100
    assert s["websiteUrl"].endswith("/via/mcp-registry") and s["repository"]["url"] == discovery.REPO_URL
    assert s["remotes"][0]["type"] == "streamable-http" and s["remotes"][0]["url"].endswith("/mcp")


def test_directory_doc_uses_known_channels_and_current_card():
    doc = (ROOT / "docs" / "AGENT_DIRECTORIES.md").read_text(encoding="utf-8")
    used = set(re.findall(r"/via/([\w-]+)", doc))
    assert used == set(discovery.VIA_CHANNELS)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert set(re.findall(r"/via/([\w-]+)", readme)) <= set(discovery.VIA_CHANNELS)
    block = doc.split("<!-- hf-card:start -->\n````markdown\n")[1].split("````\n<!-- hf-card:end -->")[0]
    assert block == discovery.dataset_card("YYYY-MM-DD", "YYYY-MM-DD", 0, "parquet", None)


# ---- index.json -----------------------------------------------------------------------------------
def test_index_lists_daily_files_newest_first(tmp_path, monkeypatch):
    monkeypatch.setenv("OBSERVATORY_RESEARCH_SALT", "r-0123456789abcdef")
    (tmp_path / "summary-2026-12-01.json").write_text("{}")
    (tmp_path / "notes.txt").write_text("x")
    e = UnifiedEvent(channel="listener", event_type="discovery_probe", actor_id="ip_x", target_id="/llms.txt",
                     timestamp=datetime(2026, 12, 2, 1, 0, tzinfo=timezone.utc))
    export_day([e], [], date(2026, 12, 2), tmp_path)
    idx = json.loads((tmp_path / "index.json").read_text())
    assert [d["date"] for d in idx["days"]] == ["2026-12-02", "2026-12-01"]
    assert "events-2026-12-02.jsonl" in idx["days"][0]["files"] and "notes.txt" not in json.dumps(idx)
    assert write_index(tmp_path)["latest"] == "summary.json"


# ---- scripts/export_dataset.py ----------------------------------------------------------------------
def _export_module():
    spec = importlib.util.spec_from_file_location("export_dataset", ROOT / "scripts" / "export_dataset.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _synthetic_public_dir(path: Path, days, rows_per_day=3):
    path.mkdir()
    for d in days:
        (path / f"summary-{d}.json").write_text(json.dumps({k: None for k in discovery.SUMMARY_FIELDS} | {"date": d}))
        with open(path / f"events-{d}.jsonl", "w") as fh:
            for i in range(rows_per_day):
                fh.write(json.dumps({"channel": "listener", "event_type": "discovery_probe", "actor": f"a_{i:012x}",
                                     "target": "/llms.txt", "minute": f"{d}T10:0{i}:00+00:00", "latency_ms": None,
                                     "signals": []}) + "\n")
    (path / "summary.json").write_text("{}")
    (path / "index.json").write_text("{}")


def test_export_dataset_builds_upload_folder(tmp_path):
    mod = _export_module()
    src, out = tmp_path / "public", tmp_path / "out"
    _synthetic_public_dir(src, ["2026-12-01", "2026-12-02", "2026-12-03"])
    (src / "summary-2026-11-30.json").write_text("{}")             # summary without events: skipped
    m = mod.build(src, out, today=date(2026, 12, 3))               # 12-03 is today: left out
    assert (m["first_day"], m["last_day"], m["event_format"], m["rows"]) == ("2026-12-01", "2026-12-02", "jsonl", 6)
    assert m["skipped_days"] == ["2026-11-30"]
    names = sorted(p.name for p in out.iterdir())
    assert names == ["README.md", "dataset-metadata.json", "events-2026-12-01.jsonl", "events-2026-12-02.jsonl",
                     "manifest.json", "summary-2026-12-01.json", "summary-2026-12-02.json"]
    card = (out / "README.md").read_text()
    assert card.startswith("---\nlicense: cc-by-4.0\n") and 'data_files: "events-*.jsonl"' in card
    assert "- n<1K" in card and "2026-12-01 to 2026-12-02 (2 daily files)" in card and "year         = {2026}" in card
    kaggle = json.loads((out / "dataset-metadata.json").read_text())
    assert kaggle["id"] == "KAGGLE_USERNAME/technihub-agent-observatory" and kaggle["licenses"] == [{"name": "CC-BY-4.0"}]
    assert 6 <= len(kaggle["title"]) <= 50 and 20 <= len(kaggle["subtitle"]) <= 80
    f = {x["name"]: x for x in m["files"]}
    assert len(f["events-2026-12-01.jsonl"]["sha256"]) == 64 and f["events-2026-12-01.jsonl"]["rows"] == 3
    m2 = mod.build(src, tmp_path / "out2", today=date(2026, 12, 3), include_today=True)
    assert m2["last_day"] == "2026-12-03"


def test_export_dataset_refuses_unexpected_fields_and_non_empty_output(tmp_path):
    mod = _export_module()
    src = tmp_path / "public"
    _synthetic_public_dir(src, ["2026-12-01"])
    out = tmp_path / "out"
    out.mkdir()
    (out / "old.txt").write_text("x")
    with pytest.raises(SystemExit):
        mod.build(src, out, today=date(2026, 12, 5))
    with open(src / "events-2026-12-01.jsonl", "a") as fh:
        fh.write(json.dumps({"channel": "bluesky", "payload": "text that must not be published"}) + "\n")
    with pytest.raises(ValueError, match="payload"):
        mod.build(src, tmp_path / "fresh", today=date(2026, 12, 5))
    with pytest.raises(SystemExit):
        mod.build(src, tmp_path / "none", today=date(2026, 12, 1))   # no finished day


def test_export_dataset_prefers_parquet_only_when_every_day_has_it(tmp_path):
    mod = _export_module()
    src = tmp_path / "public"
    _synthetic_public_dir(src, ["2026-12-01", "2026-12-02"])
    (src / "events-2026-12-01.parquet").write_bytes(b"PAR1")
    m = mod.build(src, tmp_path / "a", today=date(2026, 12, 5))
    assert m["event_format"] == "jsonl"
    if importlib.util.find_spec("pyarrow") is not None:
        return  # the stand-in bytes above are not a real Parquet file
    m = mod.build(src, tmp_path / "b", today=date(2026, 12, 5), fmt="parquet")
    assert m["skipped_days"] == ["2026-12-02"] and m["files"][1]["name"] == "events-2026-12-01.parquet"


def test_ai_catalog_and_server_card():
    plain, feed = nodes()
    r = get(feed, "/.well-known/ai-catalog.json")
    assert r.status == 200 and r.content_type == "application/ai-catalog+json"
    cat = json.loads(r.body)
    assert cat["specVersion"] == "1.0" and len(cat["entries"]) == 1
    e = cat["entries"][0]
    assert e["type"] == "application/mcp-server-card+json" and e["url"].endswith("/mcp/server-card")
    card = get(feed, "/mcp/server-card")
    assert card.status == 200 and card.content_type == "application/mcp-server-card+json"
    c = json.loads(card.body)
    sj = json.loads((ROOT / "server.json").read_text())
    assert c["name"] == sj["name"] and c["remotes"][0]["type"] == "streamable-http"
    assert json.loads(get(plain, "/.well-known/ai-catalog.json").body)["entries"] == []
    assert get(plain, "/mcp/server-card").status == 404
