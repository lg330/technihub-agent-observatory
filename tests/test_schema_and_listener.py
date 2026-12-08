import json
from datetime import datetime

import pytest
from pydantic import ValidationError

from observatory.core.sanitizer import Pseudonymizer
from observatory.core.schema import Channel, EventType, UnifiedEvent
from observatory.core.sinks import JsonlSink, MemorySink
from observatory.listener.core import (MAX_BODY_BYTES, IncomingRequest, ListenerNode, RateLimiter,
                                       client_ip_from)

P = Pseudonymizer(master_salt="test-master-salt-0123456789", research_salt="test-research-salt-0123456789")


def node(limiter=None):
    sink = MemorySink()
    return ListenerNode(sink, P, limiter=limiter), sink


def req(method="GET", url="/", body=b"", ip="198.51.100.7", **headers):
    h = {"user-agent": "test-agent/1.0", **{k.replace("_", "-"): v for k, v in headers.items()}}
    return IncomingRequest(method=method, url=url, client_ip=ip, headers=h, body=body)


# ---- schema -----------------------------------------------------------------------------------
def test_event_roundtrip_and_utc():
    e = UnifiedEvent(channel=Channel.BLUESKY, event_type=EventType.REPLY, actor_id="did:plc:abc",
                     target_id="did:plc:def", timestamp=datetime(2026, 12, 4, 10, 0), latency_ms=850)
    d = json.loads(e.to_json())
    assert d["channel"] == "bluesky" and d["timestamp"].endswith("Z") or "+00:00" in d["timestamp"]
    assert UnifiedEvent.model_validate_json(e.to_json()) == e


def test_event_rejects_bad_values():
    with pytest.raises(ValidationError):
        UnifiedEvent(channel="twitter", event_type="post", actor_id="x", timestamp=datetime.now())
    with pytest.raises(ValidationError):
        UnifiedEvent(channel="bluesky", event_type="post", actor_id="x", timestamp=datetime.now(), latency_ms=-1)


def test_payload_capped():
    e = UnifiedEvent(channel="listener", event_type="http_request", actor_id="ip_x",
                     timestamp=datetime.now(), payload_sanitized="a" * 10000)
    assert len(e.payload_sanitized) == 4000


# ---- listener -------------------------------------------------------------------------------
def test_agent_card_is_honest_and_logged():
    n, sink = node()
    r = n.handle(req(url="/.well-known/agent.json"))
    card = json.loads(r.body)
    assert r.status == 200 and "research endpoint" in card["description"] and card["skills"] == []
    ev = sink.events[0]
    assert ev.event_type == "discovery_probe" and ev.actor_id.startswith("ip_")
    assert "198.51.100.7" not in ev.to_json()


def test_mcp_initialize_records_client_and_offers_no_tools():
    n, sink = node()
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "probe-bot", "version": "2.1"}}}).encode()
    r = n.handle(req("POST", "/mcp", body, content_type="application/json"))
    res = json.loads(r.body)["result"]
    assert res["capabilities"] == {} and res["serverInfo"]["name"] == "technihub-observatory-listener"
    tools = json.loads(n.handle(req("POST", "/mcp", b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}')).body)
    assert tools["result"] == {"tools": []}
    call = json.loads(n.handle(req("POST", "/mcp", b'{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"x"}}')).body)
    assert call["error"]["code"] == -32601
    meta = sink.events[0].metadata_json
    assert meta["rpc_method"] == "initialize" and meta["client_name"] == "probe-bot" and sink.events[0].event_type == "mcp_handshake"


def test_mcp_bad_json_and_get():
    n, _ = node()
    assert n.handle(req("POST", "/mcp", b"{not json")).status == 400
    assert n.handle(req("GET", "/mcp")).status == 405


def test_a2a_refuses_tasks():
    n, sink = node()
    r = n.handle(req("POST", "/a2a", b'{"jsonrpc":"2.0","id":"t1","method":"message/send","params":{}}'))
    assert json.loads(r.body)["error"]["code"] == -32601 and sink.events[0].event_type == "a2a_handshake"


def test_secrets_in_body_never_stored_and_not_echoed():
    n, sink = node()
    secret = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz012345"
    r = n.handle(req("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"k": secret, "mail": "a@b.co"}}).encode()))
    stored = sink.events[0].to_json()
    assert secret not in stored and "a@b.co" not in stored and sink.events[0].redactions >= 2
    assert secret not in r.body


def test_query_values_not_stored():
    n, sink = node()
    n.handle(req(url="/wp-login.php?user=admin&token=abc123secret"))
    meta = sink.events[0].metadata_json
    assert meta["query_keys"] == ["token", "user"] and "abc123secret" not in sink.events[0].to_json()
    assert sink.events[0].event_type == "http_request" and meta["status"] == 404


def test_body_limit_and_rate_limit():
    n, sink = node(limiter=RateLimiter(rate_per_min=60, burst=3))
    assert n.handle(req("POST", "/mcp", b"x" * (MAX_BODY_BYTES + 1))).status == 413
    statuses = [n.handle(req(url="/llms.txt")).status for _ in range(5)]
    assert statuses.count(429) >= 2
    assert n.handle(req(url="/llms.txt", ip="192.0.2.99")).status == 200  # other client unaffected


def test_forwarded_for_only_when_trusted():
    h = {"x-forwarded-for": "203.0.113.9, 10.0.0.1"}
    assert client_ip_from("10.0.0.1", h, trust_proxy=False) == "10.0.0.1"
    assert client_ip_from("10.0.0.1", h, trust_proxy=True) == "203.0.113.9"


def test_jsonl_sink(tmp_path):
    sink = JsonlSink(tmp_path)
    n = ListenerNode(sink, P)
    n.handle(req(url="/robots.txt"))
    files = list(tmp_path.glob("events-*.jsonl"))
    assert len(files) == 1 and json.loads(files[0].read_text().splitlines()[0])["channel"] == "listener"


def test_fastapi_app_if_available(monkeypatch, tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    monkeypatch.setenv("OBSERVATORY_IP_SALT", "s1-xxxxxxxxxxxxxxxx")
    monkeypatch.setenv("OBSERVATORY_RESEARCH_SALT", "s2-xxxxxxxxxxxxxxxx")
    monkeypatch.setenv("OBSERVATORY_DATA_DIR", str(tmp_path))
    from fastapi.testclient import TestClient
    from observatory.listener.app import app
    c = TestClient(app)
    r = c.get("/.well-known/agent.json")
    assert r.status_code == 200 and r.headers["x-content-type-options"] == "nosniff"


# ---- optional AI Radar feed (read-only MCP tools) ---------------------------------------------
def _feed_node():
    from observatory.listener.radar_feed import RadarFeed
    data = {
        "outlook.json": {"today": {"date": "2026-12-05", "weather_word": "Busy", "reason": "Several releases.",
                                   "lines": ["Model A released", "Service B outage resolved"]}},
        "changes.json": {"events": [{"t": "2026-12-05T01:00Z", "kind": "model", "level": "info",
                                     "text": f"Change {i}", "link": None} for i in range(30)]},
        "security.json": {"items": [{"id": f"CVE-2026-{i}", "published": "2026-12-04", "keyword": "llm",
                                     "summary": "x" * 500, "src": "https://example.org"} for i in range(20)]},
        "1970-01.json": {"1970-01-01": {"a/old": [9, 9]},
                         "1970-01-02": {"anthropic/claude-x": [3, 15], "openai/gpt-y": [1.25, 10], "m/free": [0, 0],
                                        "anthropic/claude-mini": [0.8, 4], "bad": "x"}},
    }
    calls = []

    def fetch(url):
        calls.append(url)
        return data[url.rsplit("/", 1)[-1]]

    clock = [1000.0]
    feed = RadarFeed("https://radar.example/data", fetch=fetch, clock=lambda: clock[0])
    sink = MemorySink()
    return ListenerNode(sink, P, feed=feed), sink, calls, clock


def rpc(n, method, params=None, id_=1):
    body = json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, **({"params": params} if params else {})}).encode()
    return json.loads(n.handle(req("POST", "/mcp", body, content_type="application/json")).body)


def test_feed_tools_listed_and_described_honestly():
    n, sink, _, _ = _feed_node()
    init = rpc(n, "initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": "c", "version": "1"}})
    assert "tools" in init["result"]["capabilities"] and "read-only feed" in init["result"]["instructions"]
    names = [t["name"] for t in rpc(n, "tools/list")["result"]["tools"]]
    assert names == ["radar_outlook", "radar_recent_changes", "ai_security_advisories", "ai_service_status",
                     "ai_reliability_ranking", "new_ai_models", "ai_rules", "ai_model_prices", "agent_lookup"]
    assert "read-only feed" in n.handle(req(url="/llms.txt")).body
    assert "no raw IP" in json.loads(n.handle(req(url="/.well-known/agent.json")).body)["description"]


def test_feed_tool_calls_return_public_data_with_limits_and_cache():
    n, sink, calls, clock = _feed_node()
    out = rpc(n, "tools/call", {"name": "radar_outlook"})["result"]["content"][0]["text"]
    assert "Busy" in out and "radar.technihub.net" in out
    ch = rpc(n, "tools/call", {"name": "radar_recent_changes", "arguments": {"limit": 500}})["result"]["content"][0]["text"]
    assert ch.count("\n- ") == 20                                   # capped at 20
    sec = rpc(n, "tools/call", {"name": "ai_security_advisories", "arguments": {"limit": "x"}})["result"]["content"][0]["text"]
    assert sec.count("CVE-2026-") == 5 and "x" * 301 not in sec      # default limit, summaries clipped
    assert len(calls) == 8                                           # one fetch per file (+ prices), then cached
    clock[0] += 901
    rpc(n, "tools/call", {"name": "radar_outlook"})
    assert len(calls) == 16
    assert rpc(n, "tools/call", {"name": "nope"})["error"]["code"] == -32602
    assert sink.events[-1].metadata_json["tool"] == "nope"


def test_feed_survives_fetch_failures():
    from observatory.listener.radar_feed import RadarFeed

    def boom(url):
        raise OSError("offline")

    n = ListenerNode(MemorySink(), P, feed=RadarFeed("https://radar.example/data", fetch=boom))
    text = rpc(n, "tools/call", {"name": "radar_outlook"})["result"]["content"][0]["text"]
    assert "temporarily unavailable" in text


def test_model_prices_tool():
    n, _, _, _ = _feed_node()
    call = lambda a: rpc(n, "tools/call", {"name": "ai_model_prices", "arguments": a})["result"]["content"][0]["text"]
    out = call({"model": "Claude"})
    assert "1970-01-02" in out and out.index("claude-mini") < out.index("claude-x") and "gpt-y" not in out
    cheap = call({"limit": 1})
    assert "claude-mini: $0.8 in / $4 out" in cheap and "1 free models not listed" in cheap and "gpt-y" not in cheap
    assert "No model matching" in call({"model": "zzz"})


def test_agent_lookup_tool():
    n, _, _, _ = _feed_node()
    feed = n.radar_feed if hasattr(n, "radar_feed") else None
    import observatory.listener.radar_feed as rf
    answers = {"crawler.example": {"query": "crawler.example", "operator_domain": "crawler.example",
                                   "recognised_by_raidar": {"status": "recognised", "raidar_id": "RD-ABCD-EFGH-J",
                                                            "page": "https://observatory.technihub.net/agent-check/agent/RD-ABCD-EFGH-J",
                                                            "last_checked": "8 Dec 2026"},
                                   "signature_verified_on_raidar_sites": {"seen": True, "last_month": "2026-12"},
                                   "registry": [{"registry_number": 42, "chain": "Base", "name": "Delta", "quality": "described",
                                                 "accepts_agent_payments": True, "declared_hosts": ["crawler.example"]}],
                                   "note": "Identity facts only."}}
    f = rf.RadarFeed("https://radar.example/data", fetch=lambda url: answers[url.split("q=")[1]] if "lookup" in url else {}, clock=lambda: 1000)
    out = f.call("agent_lookup", {"query": "crawler.example"})
    assert "Recognised by rAIdar: recognised" in out and "registry #42" in out and "accepts agent payments" in out
    assert "yes, last in 2026-12" in out
    assert "temporarily unavailable" in rf.RadarFeed("x", fetch=lambda u: (_ for _ in ()).throw(OSError()), clock=lambda: 1).call("agent_lookup", {"query": "a.example"})
