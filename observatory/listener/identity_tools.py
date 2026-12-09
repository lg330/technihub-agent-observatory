"""rAIdar Agent Identity: a second, read-only MCP server for AI agent builders, served at /identity/mcp.

It helps builders check how websites see their agent: start the free Agent check, read its report, look up an
operator's public identity facts, list the agents Recognised by rAIdar, and get the free signing library. Every
answer comes from public rAIdar pages (observatory.technihub.net/agent-check/...); nothing about other visitors is
returned. Inputs are short, pattern-checked values only.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

AGENT_CHECK = os.environ.get("RADAR_AGENT_CHECK_URL", "https://observatory.technihub.net/agent-check").rstrip("/")
LIBRARY_URL = "https://github.com/lg330/technihub-agent-observatory/tree/main/sdk/agent-signing"
SERVER_NAME = "net.technihub/agent-identity"
SERVER_TITLE = "rAIdar Agent Identity"
DESCRIPTION = ("rAIdar Agent Identity: free tools for AI agent builders. Check whether your agent's Web Bot Auth "
               "signature verifies, read your Agent check report, look up an operator's public identity facts, see "
               "the agents Recognised by rAIdar, and get a small open-source signing library. Read-only; identity "
               "facts only, not a safety or quality rating. Requests are logged in pseudonymized form. "
               "Contact: raidar@technihub.net.")

_ADDR = r"^0x[0-9a-fA-F]{40}$"
_TOKEN = r"^[A-Za-z0-9_-]{22}$"

TOOLS: list[dict[str, Any]] = [
    {"name": "start_agent_check",
     "description": "Start a free Agent check for your AI agent. Returns step addresses your agent must fetch with its "
                    "normal headers (including its Web Bot Auth signature, if it signs) and the report address. "
                    "Optionally declare the agent's payment wallet to get a wallet-proof message to sign "
                    "(personal_sign or Sign-In with Ethereum; no transaction, no cost).",
     "inputSchema": {"type": "object", "properties": {
         "wallet": {"type": "string", "pattern": _ADDR, "description": "Optional: the agent's wallet address (0x...)."},
         "model": {"type": "string", "pattern": r"^[A-Za-z0-9 ._:/-]{1,60}$", "description": "Optional: model name."},
         "framework": {"type": "string", "pattern": r"^[A-Za-z0-9 ._:/-]{1,60}$",
                       "description": "Optional: agent framework."}},
                     "additionalProperties": False},
     "annotations": {"readOnlyHint": False, "openWorldHint": True}},
    {"name": "agent_check_report",
     "description": "Read the report of an Agent check you started: the name your agent showed, whether its "
                    "signature verified, whether its identity stayed consistent, and its rAIdar ID once verified.",
     "inputSchema": {"type": "object", "properties": {
         "check_id": {"type": "string", "pattern": _TOKEN, "description": "The check_id from start_agent_check."}},
                     "required": ["check_id"], "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": True}},
    {"name": "agent_lookup",
     "description": "Who is this AI agent? Give an operator's domain, a rAIdar ID (RD-XXXX-XXXX-X) or an ERC-8004 "
                    "registry number on Base. Returns public identity facts only.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "pattern": r"^[A-Za-z0-9 ._:/-]{1,200}$",
                   "description": "Operator domain, rAIdar ID or registry number."}},
                     "required": ["query"], "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": True}},
    {"name": "recognised_agents",
     "description": "The AI agents currently Recognised by rAIdar (operators that opted in and passed the weekly "
                    "checks), with their public pages. Takes no arguments.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": True}},
    {"name": "signing_guide",
     "description": "How to sign your agent's HTTP requests with Web Bot Auth (RFC 9421 HTTP Message Signatures), "
                    "with the free Apache-2.0 library for Python or JavaScript.",
     "inputSchema": {"type": "object", "properties": {
         "language": {"type": "string", "enum": ["python", "javascript"], "default": "python"}},
                     "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
]

GUIDES = {
    "python": ("from raidar_sign import Signer\n"
               "s = Signer.generate()                      # once; keep s.private_key_b64() secret\n"
               "# publish s.directory_json() at https://<your-domain>/.well-known/http-message-signatures-directory\n"
               "hdrs = s.headers(url, 'https://<your-domain>/.well-known/http-message-signatures-directory')\n"
               "requests.get(url, headers=hdrs)"),
    "javascript": ("import { Signer } from './raidar-sign.mjs';\n"
                   "const s = await Signer.generate();          // once; keep the private key secret\n"
                   "// publish s.directoryJson() at https://<your-domain>/.well-known/http-message-signatures-directory\n"
                   "const headers = await s.headers(url, 'https://<your-domain>/.well-known/http-message-signatures-directory');\n"
                   "await fetch(url, { headers });"),
}


def _http_get(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "technihub-observatory/0.1 (+https://observatory.technihub.net/privacy)",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=6) as r:
        return json.loads(r.read(1_000_000))


def _clip(v: Any, n: int) -> str:
    s = " ".join(str(v or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


class IdentityTools:
    tools = TOOLS

    def __init__(self, fetch: Callable[[str], Any] = _http_get, lookup: Optional[Callable[[str], Optional[str]]] = None):
        self.fetch = fetch
        self.lookup = lookup          # the rAIdar feed's agent_lookup, so both servers answer the same way

    def call(self, name: str, args: Optional[dict]) -> Optional[str]:
        args = args if isinstance(args, dict) else {}
        if name not in {t["name"] for t in TOOLS}:
            return None
        if name == "signing_guide":
            lang = args.get("language") if args.get("language") in GUIDES else "python"
            return (f"Sign your agent's requests with Web Bot Auth ({lang}):\n{GUIDES[lang]}\n"
                    f"Library and README (Apache-2.0): {LIBRARY_URL}\n"
                    "Then run start_agent_check to see whether the signature verifies.")
        if name == "agent_lookup":
            if self.lookup is None:
                return "Agent lookup is temporarily unavailable."
            return self.lookup("agent_lookup", {"query": str(args.get("query") or "")[:200]})
        try:
            if name == "start_agent_check":
                q = {k: str(args[k]) for k in ("wallet", "model", "framework")
                     if args.get(k) and re.fullmatch(TOOLS[0]["inputSchema"]["properties"][k]["pattern"], str(args[k]))}
                d = self.fetch(f"{AGENT_CHECK}/start" + ("?" + urllib.parse.urlencode(q) if q else ""))
                out = [f"Agent check started: {_clip(d.get('check_id'), 64)}",
                       "Have your agent fetch these addresses in order, with the headers it normally sends:"]
                out += [f"- {_clip(u, 200)}" for u in (d.get("steps") or [])[:5]]
                out.append(f"Then read the report: {_clip(d.get('report'), 200)} (or call agent_check_report).")
                wp = d.get("wallet_proof") or {}
                if wp.get("message"):
                    out.append("Wallet proof (optional): sign this exact text with the wallet (personal_sign), then "
                               f"open {AGENT_CHECK}/w/{_clip(d.get('check_id'), 64)}?sig=<0x signature> within the hour:")
                    out.append(str(wp["message"])[:400])
                    if wp.get("siwe_message"):
                        out.append("Or sign this Sign-In with Ethereum message instead:")
                        out.append(str(wp["siwe_message"])[:700])
                return "\n".join(out)
            if name == "agent_check_report":
                tok = str(args.get("check_id") or "")
                if not re.fullmatch(_TOKEN, tok):
                    return "Give the check_id returned by start_agent_check."
                d = self.fetch(f"{AGENT_CHECK}/r/{tok}")
                if not isinstance(d, dict) or not d:
                    return "No report for that check yet (checks expire after an hour)."
                keys = ("status", "name_shown", "signature", "signer", "identity_consistent", "raidar_id", "wallet_proven")
                return "\n".join(["Agent check report:"] + [f"- {k}: {_clip(d.get(k), 120)}" for k in keys if k in d]
                                 + ["Identity facts only, not a safety or quality rating."])
            if name == "recognised_agents":
                d = self.fetch(f"{AGENT_CHECK}/recognised.json")
                rows = (d.get("agents") if isinstance(d, dict) else d) or []
                if not rows:
                    return "No agents are Recognised by rAIdar yet. Start with start_agent_check."
                return "\n".join(["Agents Recognised by rAIdar:"] + [
                    f"- {_clip(r.get('name'), 60)} ({_clip(r.get('operator') or r.get('domain'), 80)})"
                    + (f": {_clip(r.get('page'), 160)}" if r.get("page") else "") for r in rows[:30] if isinstance(r, dict)])
        except Exception:
            return "rAIdar Agent check is temporarily unavailable. See " + AGENT_CHECK
        return None
