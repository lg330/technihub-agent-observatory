"""The second MCP server, rAIdar Agent Identity, at /identity/mcp."""
import json

from observatory.core.sanitizer import Pseudonymizer
from observatory.core.sinks import MemorySink
from observatory.listener.core import IncomingRequest, ListenerNode
from observatory.listener.identity_tools import TOOLS, IdentityTools
from observatory.listener.radar_feed import RadarFeed

P = Pseudonymizer(master_salt="test-master-salt-0123456789", research_salt="test-research-salt-0123456789")


def rpc(node, path, method, params=None, id_=1):
    body = json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}).encode()
    r = node.handle(IncomingRequest(method="POST", url=path, client_ip="192.0.2.5", headers={}, body=body))
    return json.loads(r.body)


def test_identity_server_lists_its_own_tools_and_the_radar_server_is_unchanged():
    node = ListenerNode(MemorySink(), P, feed=RadarFeed("https://radar.example/data", fetch=lambda u: {}))
    init = rpc(node, "/identity/mcp", "initialize", {"protocolVersion": "2025-06-18"})
    assert init["result"]["serverInfo"]["title"] == "rAIdar Agent Identity"
    names = [t["name"] for t in rpc(node, "/identity/mcp", "tools/list")["result"]["tools"]]
    assert names == [t["name"] for t in TOOLS]
    radar = [t["name"] for t in rpc(node, "/mcp", "tools/list")["result"]["tools"]]
    assert "start_agent_check" not in radar and "radar_outlook" in radar
    guide = rpc(node, "/identity/mcp", "tools/call", {"name": "signing_guide", "arguments": {"language": "javascript"}})
    assert "raidar-sign.mjs" in guide["result"]["content"][0]["text"]
    assert rpc(node, "/identity/mcp", "tools/call", {"name": "nope"})["error"]["code"] == -32602


def test_identity_tools_use_public_agent_check_pages_only():
    seen = []

    def fetch(url):
        seen.append(url)
        if "/start" in url:
            return {"check_id": "A" * 22, "steps": ["https://o.example/s/x/1"], "report": "https://o.example/r/x",
                    "wallet_proof": {"message": "rAIdar wallet proof", "siwe_message": "o.example wants you to sign in"}}
        if "/r/" in url:
            return {"status": "done", "signature": "verified", "raidar_id": "RD-AAAA-BBBB-C"}
        return {"agents": [{"name": "Op", "operator": "op.example", "page": "https://o.example/agent/RD"}]}
    t = IdentityTools(fetch=fetch, lookup=lambda n, a: "lookup " + a["query"])
    out = t.call("start_agent_check", {"wallet": "0x" + "ab" * 20, "model": "bad<script>"})
    assert "Sign-In with Ethereum" in out and "wallet=0x" in seen[0] and "model" not in seen[0]
    assert "verified" in t.call("agent_check_report", {"check_id": "A" * 22})
    assert t.call("agent_check_report", {"check_id": "../x"}).startswith("Give the check_id")
    assert "op.example" in t.call("recognised_agents", {})
    assert t.call("agent_lookup", {"query": "op.example"}) == "lookup op.example"
    assert all(u.startswith("https://observatory.technihub.net/agent-check/") for u in seen)


def test_a2a_message_send_answers_with_a_lookup_message():
    node = ListenerNode(MemorySink(), P, feed=RadarFeed("https://radar.example/data", fetch=lambda u: {"error": "x"}))
    r = rpc(node, "/a2a", "message/send", {"message": {"role": "user", "messageId": "m1",
                                                       "parts": [{"kind": "text", "text": "who is op.example"}]}})
    assert r["result"]["kind"] == "message" and r["result"]["role"] == "agent"
    assert "op.example" in r["result"]["parts"][0]["text"] or "Not understood" in r["result"]["parts"][0]["text"]
    bad = rpc(node, "/a2a", "message/send", {"message": {"parts": [{"kind": "text", "text": "<script>"}]}})
    assert "Send an AI agent operator" in bad["result"]["parts"][0]["text"]
    assert rpc(node, "/a2a", "tasks/get", {})["error"]["code"] == -32601
