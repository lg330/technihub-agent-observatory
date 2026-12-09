"""Active Listener Node logic, kept free of any web framework so it can be tested anywhere.

The node is honest about what it is: its Agent Card, MCP server info, llms.txt and OpenAPI
description (built in observatory/discovery.py) all say it is a research endpoint that logs requests in pseudonymized form. By default it offers no tools, data
or tasks; optionally (RadarFeed) it offers a small read-only feed of rAIdar by TechniHub.
It never echoes request content back and stores only sanitized excerpts.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from ..core.pathmask import mask_path, query_names
from ..core.sanitizer import Pseudonymizer, Sanitizer
from ..core.schema import Channel, EventType, UnifiedEvent
from .. import discovery

log = logging.getLogger("observatory.listener")

VERSION = "0.1.0"
MAX_BODY_BYTES = 16 * 1024
MAX_EXCERPT = 500
PUBLIC_BASE_URL = os.environ.get("OBSERVATORY_PUBLIC_URL", "https://observatory.example")
PRIVACY_URL = PUBLIC_BASE_URL.rstrip("/") + "/privacy"

DISCOVERY_PATHS = {
    "/.well-known/agent.json", "/.well-known/agent-card.json", "/.well-known/ai-plugin.json",
    "/.well-known/mcp.json", "/.well-known/mcp", "/llms.txt", "/llms-full.txt", "/robots.txt",
    "/.well-known/security.txt", "/openapi.json", "/.well-known/ai-catalog.json",
}
KEPT_HEADERS = ("accept", "content-type", "accept-language", "accept-encoding")

MCP_URL = os.environ.get("OBSERVATORY_MCP_URL", "").strip() or PUBLIC_BASE_URL.rstrip("/") + "/mcp"

DESCRIPTION = ("Public research endpoint run by TechniHub to study how AI agents discover services. "
               "Requests to this host are logged in pseudonymized form (no raw IP addresses are stored). "
               "No tools or tasks are offered; aggregated research data is published under /data/.")
DESCRIPTION_WITH_FEED = ("Public research endpoint run by TechniHub to study how AI agents discover and use services. "
                         "Its MCP endpoint offers a small read-only feed from rAIdar by TechniHub "
                         "(today's AI outlook, recent changes, AI security advisories). Requests to this host are "
                         "logged in pseudonymized form (no raw IP addresses are stored). No tasks are accepted. "
                         "Aggregated research data is published under /data/. Contact: raidar@technihub.net.")

SECURITY_TXT = ("Contact: mailto:" + discovery.CONTACT_EMAIL + "\n"
                "Expires: 2027-12-31T23:59:59Z\n"
                "Preferred-Languages: en, ar, fr\n"
                "Policy: " + PUBLIC_BASE_URL.rstrip("/") + "/privacy\n")

ROBOTS_TXT = "User-agent: *\nAllow: /\n# Public research endpoint run by TechniHub. See /llms.txt and /privacy.\n"

PRIVACY_TXT = f"""TechniHub Agent Observatory listener: privacy notice

What is logged for each request: time, method, the path with email addresses, long numbers and
opaque tokens masked (at most 200 characters), the names of query parameters (masked; query values
are never stored), the user agent, a few content-negotiation headers, and a sanitized excerpt of the
request body (at most {MAX_EXCERPT} characters, after removing personal data and secrets).

IP addresses are never stored. They are replaced by a token that changes every day, so a visitor
cannot be followed from one day to the next.

Raw events are deleted after 30 days. What is published under /data/ (CC BY 4.0): daily counts, and
one row per event with daily-rotating pseudonymous tokens, the time truncated to the minute and, for
this endpoint, a normalised route only (for example /mcp, /llms.txt, /.well-known/<name>,
/via/<channel>, /data/*, or /{{other}} for anything else). Raw paths, query parameter names and
values, request bodies, user agents and IP addresses are never published.

Request metadata (the same fields, never request bodies) is also passed to TechniHub's traffic
analysis service on this server, which replaces addresses with daily-changing tokens before
anything is stored. Anonymized patterns (never personal data or request content) may be used to
improve TechniHub's commercial agent-detection products.

Signed requests: when an automated program signs its requests (Web Bot Auth), the analysis service
checks the signature and keeps only the result, never the signed values.

Network kind: before an address is replaced, TechniHub's analysis service notes which kind of network
the request comes from (for example "cloud:aws" or "crawler:googlebot"), using lists the providers
publish themselves, and keeps only that label, never the address.

Automated programs: a daily summary per automated program (its name or identifier, the network label,
whether it signed its requests and counts of what it did) is kept for up to two years, without visitor
tokens, request paths or IP addresses. Visits that look like people are never included.

Payment wallets: when an automated program pays through a web payment protocol (such as x402), or its
builder declares its wallet in the Agent check, only a one-way code of the paying wallet is kept, made
with a secret key, never the wallet address; it becomes part of that program's summary and may be
related to the wallet's public payment history.

Agent check (/agent-check/): an identity self-test for AI agent builders. For each check request it
records the user agent, which standard headers were sent (as a short code), the network kind and the
outcome of the Web Bot Auth signature check, never the signed values, and, only if the builder adds them, the names of
the AI model and agent framework. No IP addresses are stored; results are kept 30 days and used to
improve agent identification.

rAIdar on other websites (script-only installs): some websites use a script tag that reports
page views to TechniHub's analysis service directly. For these visits it receives the page address
without query strings, counts of clicks, key presses and scrolls, time on the page and whether the
browser looks automated; no cookies, page content or form content. Your network address is processed
in memory only, to derive a network type and a code that changes every day, and is then discarded;
these requests are excluded from this server's logs. Records are deleted after 30 days.

Questions or deletion requests: https://technihub.net/contact/
"""


class RateLimiter:
    """Token bucket per pseudonymized client. In memory: one node, restarts reset it (acceptable)."""

    def __init__(self, rate_per_min: int = 60, burst: int = 20):
        self.rate = rate_per_min / 60.0
        self.burst = burst
        self._b: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            tokens, last = self._b.get(key, (float(self.burst), now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            if tokens < 1:
                self._b[key] = (tokens, now)
                return False
            self._b[key] = (tokens - 1, now)
            if len(self._b) > 100_000:  # bound memory
                self._b.clear()
            return True


@dataclass
class IncomingRequest:
    method: str
    url: str                       # path + query as received
    client_ip: str
    headers: dict[str, str]        # lower-case names
    body: bytes = b""


@dataclass
class Reply:
    status: int
    content_type: str
    body: str
    headers: dict[str, str] = field(default_factory=dict)


def classify(path: str) -> EventType:
    if path.rstrip("/") == "/identity/mcp":
        return EventType.MCP_HANDSHAKE
    if path.rstrip("/").endswith("/mcp/server-card"):
        return EventType.DISCOVERY_PROBE
    if path.startswith("/mcp"):
        return EventType.MCP_HANDSHAKE
    if path.startswith("/a2a"):
        return EventType.A2A_HANDSHAKE
    if path in DISCOVERY_PATHS or path.startswith("/.well-known/"):
        return EventType.DISCOVERY_PROBE
    return EventType.HTTP_REQUEST


def _jsonrpc(id_: Any, result: Any = None, error: Optional[dict] = None) -> str:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": id_ if isinstance(id_, (str, int)) else None}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    return json.dumps(msg)


def _parse_json(body: bytes) -> tuple[Optional[Any], Optional[str]]:
    if not body:
        return None, "empty body"
    try:
        return json.loads(body.decode("utf-8", errors="strict")), None
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, "parse error"


class ListenerNode:
    def __init__(self, sink, pseudonymizer: Pseudonymizer, sanitizer: Optional[Sanitizer] = None,
                 limiter: Optional[RateLimiter] = None, feed=None):
        self.sink = sink
        self.feed = feed
        self.description = DESCRIPTION_WITH_FEED if feed else DESCRIPTION
        self.card = discovery.agent_card(PUBLIC_BASE_URL, MCP_URL, self.description, VERSION, bool(feed))
        self.llms = discovery.llms_txt(PUBLIC_BASE_URL, MCP_URL, self.description, bool(feed))
        self.openapi = discovery.dumps(discovery.openapi(PUBLIC_BASE_URL, VERSION, bool(feed)))
        self.catalog = discovery.dumps(discovery.ai_catalog(MCP_URL, bool(feed)))
        self.server_card = discovery.dumps(discovery.server_card(MCP_URL, self.description, VERSION)) if feed else None
        # Second MCP server (rAIdar Agent Identity) at /identity/mcp, for agent builders; offered with the feed.
        from .identity_tools import IdentityTools
        self.identity = IdentityTools(lookup=feed.call) if feed else None
        self.pseudo = pseudonymizer
        self.sanitizer = sanitizer or Sanitizer(pseudonymizer)
        self.limiter = limiter or RateLimiter()

    # ---- responses -------------------------------------------------------------------------
    def _mcp(self, req: IncomingRequest, meta: dict[str, Any], identity: bool = False) -> Reply:
        if req.method == "GET":
            return Reply(405, "text/plain", "This research endpoint does not offer a server-sent event stream.\n", {"Allow": "POST"})
        if req.method != "POST":
            return Reply(405, "text/plain", "Method not allowed.\n", {"Allow": "POST"})
        msg, err = _parse_json(req.body)
        if err or not isinstance(msg, dict):
            meta["rpc_error"] = "parse"
            return Reply(400, "application/json", _jsonrpc(None, error={"code": -32700, "message": "Parse error"}))
        method = str(msg.get("method", ""))[:100]
        meta["rpc_method"] = method
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if method == "initialize":
            client = params.get("clientInfo") if isinstance(params.get("clientInfo"), dict) else {}
            meta["client_name"] = self.sanitizer.sanitize(str(client.get("name", ""))[:100]).text
            meta["client_version"] = self.sanitizer.sanitize(str(client.get("version", ""))[:50]).text
            proto = params.get("protocolVersion")
            meta["protocol_version"] = str(proto)[:32] if proto else None
            if identity and self.identity:
                from .identity_tools import DESCRIPTION as ID_DESC, SERVER_TITLE
                result = {"protocolVersion": proto if isinstance(proto, str) and len(proto) <= 32 else "2025-06-18",
                          "capabilities": {"tools": {"listChanged": False}},
                          "serverInfo": {"name": "raidar-agent-identity", "version": VERSION, "title": SERVER_TITLE},
                          "instructions": ID_DESC}
                return Reply(200, "application/json", _jsonrpc(msg.get("id"), result))
            result = {
                "protocolVersion": proto if isinstance(proto, str) and len(proto) <= 32 else "2025-06-18",
                "capabilities": {"tools": {"listChanged": False}} if self.feed else {},
                "serverInfo": {"name": "technihub-observatory-listener", "version": VERSION,
                               **({"title": discovery.REGISTRY_TITLE} if self.feed else {})},
                "instructions": self.description,
            }
            return Reply(200, "application/json", _jsonrpc(msg.get("id"), result))
        if method.startswith("notifications/"):
            return Reply(202, "application/json", "")
        if identity and self.identity and method == "tools/list":
            return Reply(200, "application/json", _jsonrpc(msg.get("id"), {"tools": self.identity.tools}))
        if identity and self.identity and method == "tools/call":
            name = str(params.get("name", ""))[:64]
            meta["tool"] = "identity:" + name
            text = self.identity.call(name, params.get("arguments"))
            if text is None:
                return Reply(200, "application/json", _jsonrpc(msg.get("id"), error={"code": -32602, "message": "Unknown tool"}))
            return Reply(200, "application/json", _jsonrpc(msg.get("id"), {"content": [{"type": "text", "text": text}],
                                                                            "isError": False}))
        if identity:
            empty_id = {"tools/list": {"tools": []}, "resources/list": {"resources": []}, "prompts/list": {"prompts": []},
                        "ping": {}}
            if method in empty_id:
                return Reply(200, "application/json", _jsonrpc(msg.get("id"), empty_id[method]))
            return Reply(200, "application/json", _jsonrpc(msg.get("id"), error={"code": -32601, "message": "Method not available"}))
        if self.feed and method == "tools/list":
            from .radar_feed import TOOLS
            return Reply(200, "application/json", _jsonrpc(msg.get("id"), {"tools": TOOLS}))
        if self.feed and method == "tools/call":
            name = str(params.get("name", ""))[:64]
            meta["tool"] = name
            text = self.feed.call(name, params.get("arguments"))
            if text is None:
                return Reply(200, "application/json", _jsonrpc(msg.get("id"), error={"code": -32602, "message": "Unknown tool"}))
            return Reply(200, "application/json", _jsonrpc(msg.get("id"), {"content": [{"type": "text", "text": text}],
                                                                            "isError": False}))
        empty = {"tools/list": {"tools": []}, "resources/list": {"resources": []},
                 "prompts/list": {"prompts": []}, "ping": {}}
        if method in empty:
            return Reply(200, "application/json", _jsonrpc(msg.get("id"), empty[method]))
        return Reply(200, "application/json", _jsonrpc(msg.get("id"), error={"code": -32601, "message": "Method not available on this research endpoint"}))

    def _a2a(self, req: IncomingRequest, meta: dict[str, Any]) -> Reply:
        if req.method == "GET":
            return Reply(200, "application/json", json.dumps(self.card))
        msg, err = _parse_json(req.body)
        if err or not isinstance(msg, dict):
            return Reply(400, "application/json", _jsonrpc(None, error={"code": -32700, "message": "Parse error"}))
        meta["rpc_method"] = str(msg.get("method", ""))[:100]
        # One A2A skill (with the rAIdar feed): agent identity lookup. The message text is the query; the reply is a
        # message (no task is created or kept). Anything else is refused as before.
        if self.identity and meta["rpc_method"] == "message/send":
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            m = params.get("message") if isinstance(params.get("message"), dict) else {}
            text = " ".join(str(p.get("text", "")) for p in (m.get("parts") or []) if isinstance(p, dict))[:200].strip()
            meta["tool"] = "a2a:agent_lookup"
            q = text.split()[-1] if text.split() else ""
            if not q or not all(c.isalnum() or c in "._:/-" for c in q):
                answer = ("Send an AI agent operator's domain, a rAIdar ID (RD-XXXX-XXXX-X) or an ERC-8004 registry "
                          "number, and I will return its public identity facts.")
            else:
                answer = self.identity.call("agent_lookup", {"query": q}) or "Agent lookup is temporarily unavailable."
            reply = {"kind": "message", "role": "agent", "messageId": "raidar-" + str(abs(hash((q, time.time()))))[:16],
                     "parts": [{"kind": "text", "text": answer}]}
            return Reply(200, "application/json", _jsonrpc(msg.get("id"), reply))
        return Reply(200, "application/json", _jsonrpc(msg.get("id"), error={"code": -32601, "message": "This research endpoint does not accept tasks"}))

    def _static(self, path: str) -> Optional[Reply]:
        if path in ("/.well-known/agent.json", "/.well-known/agent-card.json"):
            return Reply(200, "application/json", json.dumps(self.card))
        if path in ("/llms.txt", "/llms-full.txt"):
            return Reply(200, "text/plain; charset=utf-8", self.llms)
        if path == "/openapi.json":
            return Reply(200, "application/json", self.openapi)
        if path == "/.well-known/ai-catalog.json":
            return Reply(200, "application/ai-catalog+json", self.catalog, {"Access-Control-Allow-Origin": "*"})
        if path.rstrip("/").endswith("/mcp/server-card") and self.server_card:
            return Reply(200, "application/mcp-server-card+json", self.server_card, {"Access-Control-Allow-Origin": "*"})
        if path == "/robots.txt":
            return Reply(200, "text/plain; charset=utf-8", ROBOTS_TXT)
        if path == "/.well-known/security.txt":
            return Reply(200, "text/plain; charset=utf-8", SECURITY_TXT)
        if path in ("/privacy", "/"):
            return Reply(200, "text/plain; charset=utf-8", PRIVACY_TXT)
        if path == "/healthz":
            return Reply(200, "text/plain", "ok\n")
        return None

    # ---- main entry -------------------------------------------------------------------------
    def handle(self, req: IncomingRequest) -> Reply:
        parts = urlsplit(req.url)
        path = (parts.path or "/")[:200]
        if path == "/healthz":
            return Reply(200, "text/plain", "ok\n")

        actor = self.pseudo.ip(req.client_ip)
        if not self.limiter.allow(actor):
            return Reply(429, "text/plain", "Too many requests.\n", {"Retry-After": "60"})
        if len(req.body) > MAX_BODY_BYTES:
            self._record(req, path, parts.query, actor, {"rejected": "body_too_large"}, b"")
            return Reply(413, "text/plain", "Request too large.\n")

        meta: dict[str, Any] = {}
        etype = classify(path)
        if etype == EventType.MCP_HANDSHAKE:
            reply = self._mcp(req, meta, identity=path.rstrip("/") == "/identity/mcp")
        elif etype == EventType.A2A_HANDSHAKE:
            reply = self._a2a(req, meta)
        else:
            reply = self._static(path) or Reply(404, "text/plain", "Not found.\n")
        meta["status"] = reply.status
        self._record(req, path, parts.query, actor, meta, req.body)
        return reply

    def _record(self, req: IncomingRequest, path: str, query: str, actor: str, meta: dict[str, Any], body: bytes) -> None:
        # Mask before anything is stored: emails, long numbers and opaque tokens in the path, and
        # query parameter NAMES only (never values; a bare query without "=" is not kept).
        etype = classify(path)
        path = mask_path(path)
        ua = self.sanitizer.sanitize(req.headers.get("user-agent", "")[:300]).text
        excerpt = self.sanitizer.sanitize(body[:4096].decode("utf-8", errors="replace")[:MAX_EXCERPT]) if body else None
        metadata = {
            "method": req.method[:10],
            "path": path,
            "query_keys": query_names(query),
            "user_agent": ua,
            "headers": {h: self.sanitizer.sanitize(req.headers[h][:120]).text for h in KEPT_HEADERS if h in req.headers},
            "header_names": sorted(req.headers.keys())[:40],
            "body_bytes": len(req.body),
            **meta,
        }
        event = UnifiedEvent(
            channel=Channel.LISTENER,
            event_type=etype,
            actor_id=actor,
            target_id=path,
            timestamp=datetime.now(timezone.utc),
            payload_sanitized=excerpt.text if excerpt else "",
            redactions=excerpt.redactions if excerpt else 0,
            metadata_json=metadata,
        )
        try:
            self.sink.write(event)
        except Exception as exc:  # recording is best effort: never fail the visitor's request over it
            log.warning("event not recorded: %s", type(exc).__name__)


def client_ip_from(peer_ip: str, headers: dict[str, str], trust_proxy: bool) -> str:
    """Use X-Forwarded-For only when the node sits behind our own reverse proxy."""
    if trust_proxy and headers.get("x-forwarded-for"):
        return headers["x-forwarded-for"].split(",")[0].strip()
    return peer_ip
