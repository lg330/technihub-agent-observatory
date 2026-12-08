"""Optional read-only MCP tools backed by rAIdar by TechniHub data.

Switched on only when OBSERVATORY_RADAR_FEED_URL is set (e.g. https://radar.technihub.net/data).
The tools return public data only, never anything about other visitors, and take no free-text
input. Data is cached in memory and refreshed at most every REFRESH_S seconds.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

REFRESH_S = 900
FILES = ("outlook.json", "changes.json", "security.json", "latest.json", "reliability.json", "models_new.json",
         "regulation.json")
SITE_URL = "https://radar.technihub.net/"

TOOLS: list[dict[str, Any]] = [
    {"name": "radar_outlook",
     "description": "Today's AI outlook from rAIdar by TechniHub: a one-word summary, the reason and the main lines. Takes no arguments.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "radar_recent_changes",
     "description": "The most recent changes tracked by rAIdar by TechniHub (models, services, outages, rules).",
     "inputSchema": {"type": "object", "properties": {"limit": {
         "type": "integer", "minimum": 1, "maximum": 20, "default": 10,
         "description": "How many of the most recent changes to return, newest first (1 to 20, default 10)."}},
                     "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "ai_security_advisories",
     "description": "Recent public security advisories related to AI software, as listed on rAIdar.",
     "inputSchema": {"type": "object", "properties": {"limit": {
         "type": "integer", "minimum": 1, "maximum": 15, "default": 5,
         "description": "How many of the most recent advisories to return, newest first (1 to 15, default 5)."}},
                     "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "ai_service_status",
     "description": "Is ChatGPT, Claude, Gemini, Le Chat or DeepSeek down right now? Status from rAIdar's own checks every "
                    "15 minutes, with the company's own status page. Takes no arguments.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "ai_reliability_ranking",
     "description": "This month's reliability ranking of the main AI chat services from rAIdar's own measurements "
                    "(share of checks answered, typical answer time). Takes no arguments.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "new_ai_models",
     "description": "AI models added in the last two weeks with their list prices (US dollars per million tokens), "
                    "context size and whether the weights are open.",
     "inputSchema": {"type": "object", "properties": {"limit": {
         "type": "integer", "minimum": 1, "maximum": 30, "default": 10,
         "description": "How many of the newest models to return (1 to 30, default 10)."}},
                     "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "ai_rules",
     "description": "AI laws, rules and guidance by jurisdiction (for example eu, us, gb, ae, cn), each with its "
                    "status and source. Without a jurisdiction it lists the jurisdictions covered. Not legal advice.",
     "inputSchema": {"type": "object", "properties": {"jurisdiction": {
         "type": "string", "pattern": "^[a-z-]{2,24}$",
         "description": "Jurisdiction id, lower case (call without it to see the list)."}},
                     "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "ai_model_prices",
     "description": "Current list prices of AI models (US dollars per million input and output tokens), updated daily "
                    "by rAIdar. Give part of a model or maker name (for example 'claude', 'gpt', 'llama') to compare "
                    "models, or nothing to get the cheapest paid models.",
     "inputSchema": {"type": "object", "properties": {
         "model": {"type": "string", "pattern": "^[A-Za-z0-9 ._:/-]{1,60}$",
                   "description": "Part of the model or maker name, for example 'claude' or 'deepseek'."},
         "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10,
                   "description": "How many models to return, cheapest first (1 to 30, default 10)."}},
                     "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}},
    {"name": "agent_lookup",
     "description": "Who is this AI agent? Give an agent operator's domain (for example crawler.example.com), a rAIdar ID "
                    "(RD-XXXX-XXXX-X) or an ERC-8004 agent registry number on Base. Returns identity facts: whether the "
                    "agent is Recognised by rAIdar, whether its signed requests verified on rAIdar-monitored sites, and "
                    "its on-chain registry entries. Identity only, not a safety or quality rating.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "pattern": "^[A-Za-z0-9 ._:/-]{1,200}$",
                   "description": "Operator domain, rAIdar ID or registry number."}},
                     "required": ["query"], "additionalProperties": False},
     "annotations": {"readOnlyHint": True, "openWorldHint": True}},
]

LOOKUP_URL = os.environ.get("RADAR_LOOKUP_URL", "https://observatory.technihub.net/agent-check/lookup.json")


def _http_get(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "technihub-observatory/0.1 (+https://observatory.technihub.net/privacy)"})
    with urllib.request.urlopen(req, timeout=4) as r:
        return json.loads(r.read(2_000_000))


def _clip(v: Any, n: int) -> str:
    s = " ".join(str(v or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


class RadarFeed:
    def __init__(self, base_url: str, fetch: Callable[[str], Any] = _http_get, clock: Callable[[], float] = time.time):
        self.base = base_url.rstrip("/")
        self.fetch, self.clock = fetch, clock
        self.cache: dict[str, Any] = {}
        self.loaded_at = 0.0
        self.lock = threading.Lock()

    def _data(self) -> dict[str, Any]:
        with self.lock:
            if self.clock() - self.loaded_at >= REFRESH_S or not self.cache:
                fresh = {}
                for f in FILES:
                    try:
                        fresh[f] = self.fetch(f"{self.base}/{f}")
                    except Exception:
                        if f in self.cache:
                            fresh[f] = self.cache[f]
                # model prices: one file per month (prices/YYYY-MM.json), keyed by day
                for mon in (time.strftime("%Y-%m", time.gmtime(self.clock())),
                            time.strftime("%Y-%m", time.gmtime(self.clock() - 6 * 86400))):
                    try:
                        fresh["prices"] = self.fetch(f"{self.base}/prices/{mon}.json")
                        break
                    except Exception:
                        continue
                else:
                    if "prices" in self.cache:
                        fresh["prices"] = self.cache["prices"]
                self.cache, self.loaded_at = fresh, self.clock()
            return self.cache

    @staticmethod
    def _limit(args: dict, default: int, top: int) -> int:
        try:
            return max(1, min(top, int(args.get("limit", default))))
        except (TypeError, ValueError):
            return default

    def call(self, name: str, args: Optional[dict]) -> Optional[str]:
        """Returns the tool's text, or None if the tool does not exist."""
        args = args if isinstance(args, dict) else {}
        if name not in {t["name"] for t in TOOLS}:
            return None
        d = self._data()
        if name == "agent_lookup":
            q = str((args or {}).get("query") or "").strip()[:200]
            if not q:
                return "Give an operator domain, a rAIdar ID or an ERC-8004 registry number."
            try:
                a = self.fetch(LOOKUP_URL + "?q=" + urllib.parse.quote(q, safe=""))
            except Exception:
                return "Agent lookup is temporarily unavailable, or the query was not understood. See " + SITE_URL
            if not isinstance(a, dict) or a.get("error"):
                return "Not understood: give an operator domain, a rAIdar ID (RD-...) or a registry number."
            out = [f"Agent lookup: {_clip(q, 80)}"]
            if a.get("operator_domain"):
                out.append(f"- Operator domain: {_clip(a['operator_domain'], 80)}")
            r = a.get("recognised_by_raidar") or {}
            if r:
                out.append(f"- Recognised by rAIdar: {_clip(r.get('status'), 40)}" + (f" (ID {_clip(r.get('raidar_id'), 20)}, last checked {_clip(r.get('last_checked'), 20)}, {_clip(r.get('page'), 120)})" if r.get('raidar_id') and r.get('status') != 'not registered' else ""))
            s = a.get("signature_verified_on_raidar_sites")
            if s is not None:
                out.append("- Signed requests verified on rAIdar sites: " + (f"yes, last in {_clip(s.get('last_month'), 10)}" if s.get("seen") else "not seen"))
            for e in (a.get("registry") or [])[:5]:
                out.append(f"- ERC-8004 registry #{e.get('registry_number')} on {_clip(e.get('chain'), 10)}: '{_clip(e.get('name') or '-', 60)}', {_clip(e.get('quality'), 12)}"
                           + (", accepts agent payments" if e.get("accepts_agent_payments") else "")
                           + (f", declares {', '.join(_clip(h, 60) for h in (e.get('declared_hosts') or [])[:3])}" if e.get("declared_hosts") else ""))
            if not a.get("registry") and len(out) <= 2:
                out.append("- No identity facts found yet.")
            out.append(_clip(a.get("note") or "Identity facts only, not a safety or quality rating.", 300))
            return "\n".join(out)
        if name == "radar_outlook":
            t = (d.get("outlook.json") or {}).get("today") or {}
            if not t:
                return "The AI Radar outlook is temporarily unavailable. See " + SITE_URL
            lines = [f"AI outlook for {_clip(t.get('date'), 20)}: {_clip(t.get('weather_word') or t.get('weather'), 40)}",
                     _clip(t.get("reason"), 300)]
            lines += ["- " + _clip(x, 240) for x in (t.get("lines") or [])[:8]]
            return "\n".join(lines + [f"Source: rAIdar by TechniHub, {SITE_URL}"])
        if name == "radar_recent_changes":
            ev = sorted((d.get("changes.json") or {}).get("events") or [], key=lambda e: str(e.get("t") or ""), reverse=True)
            n = self._limit(args, 10, 20)
            if not ev:
                return "No recent changes are available right now. See " + SITE_URL
            out = [f"- {_clip(e.get('t'), 25)} [{_clip(e.get('kind'), 20)}] {_clip(e.get('text'), 240)}"
                   + (f" ({_clip(e.get('link'), 200)})" if e.get("link") else "") for e in ev[:n]]
            return "\n".join(["Recent changes on rAIdar:"] + out + [f"Source: {SITE_URL}"])
        if name == "ai_service_status":
            lt = d.get("latest.json") or {}
            ps = lt.get("providers") or []
            if not ps:
                return "AI service status is temporarily unavailable. See " + SITE_URL
            out = []
            for p in ps:
                sp = p.get("status_page") or {}
                inc = [i for i in (sp.get("incidents") or []) if i.get("status") != "resolved"][:2]
                out.append(f"- {_clip(p.get('name'), 40)}: {_clip(p.get('status'), 20)}"
                           + (f"; status page: {_clip(sp.get('description'), 80)}" if sp.get("description") else "")
                           + "".join(f"; open incident: {_clip(i.get('name'), 120)} ({_clip(i.get('impact'), 12)})" for i in inc))
            return "\n".join([f"AI service status at {_clip(lt.get('generated_at'), 25)} (rAIdar's own checks):"] + out
                             + [f"Source: rAIdar by TechniHub, {SITE_URL}"])
        if name == "ai_reliability_ranking":
            m = (d.get("reliability.json") or {}).get("this_month") or {}
            rk = m.get("ranking") or []
            if not rk:
                return "The reliability ranking is temporarily unavailable. See " + SITE_URL
            out = [f"{r.get('rank')}. {_clip(r.get('name'), 40)}: answered {r.get('answered_pct')}% of {r.get('checks')} checks, "
                   f"typical answer {r.get('median_ms')} ms" for r in rk[:10]]
            return "\n".join([f"AI reliability ranking, {_clip(m.get('month'), 10)}" + (" (month in progress)" if m.get("partial") else "") + ":"]
                             + out + [f"Source: rAIdar by TechniHub, {SITE_URL}"])
        if name == "new_ai_models":
            mn = d.get("models_new.json") or {}
            new = sorted(mn.get("new") or [], key=lambda x: str(x.get("added") or ""), reverse=True)
            n = self._limit(args, 10, 30)
            if not new:
                return "No new AI models are listed right now. See " + SITE_URL
            out = [f"- {_clip(x.get('name'), 60)} ({_clip(x.get('maker'), 30)}, added {_clip(x.get('added'), 10)}): "
                   + ("free" if x.get("free") else f"${x.get('in')} in / ${x.get('out')} out per million tokens")
                   + f", context {x.get('context')}" + (", open weights" if x.get("open") else "") for x in new[:n]]
            return "\n".join([f"New AI models ({_clip(mn.get('source'), 60)}; list prices, not a quality rating):"] + out
                             + [f"Source: rAIdar by TechniHub, {SITE_URL}"])
        if name == "ai_model_prices":
            days = d.get("prices") or {}
            day = max(days) if isinstance(days, dict) and days else None
            table = days.get(day) if day else None
            if not isinstance(table, dict) or not table:
                return "AI model prices are temporarily unavailable. See " + SITE_URL
            rows = []
            for m, v in table.items():
                try:
                    rows.append((str(m), float(v[0]), float(v[1])))
                except (TypeError, ValueError, IndexError):
                    continue
            q = str(args.get("model") or "").strip().lower()[:60]
            n = self._limit(args, 10, 30)
            if q:
                hit = sorted((r for r in rows if q in r[0].lower()), key=lambda r: (r[1] + r[2], r[0]))
                head = f"AI model prices matching '{_clip(q, 60)}' on {day} (US$ per million tokens, input / output):"
            else:
                hit = sorted((r for r in rows if r[1] + r[2] > 0), key=lambda r: (r[1] + r[2], r[0]))
                head = (f"Cheapest paid AI models on {day} (US$ per million tokens, input / output; "
                        f"{sum(1 for r in rows if r[1] + r[2] == 0)} free models not listed):")
            if not hit:
                return f"No model matching '{_clip(q, 60)}' is listed today. See {SITE_URL}"
            out = [f"- {_clip(m, 70)}: " + ("free" if a + b == 0 else f"${a:g} in / ${b:g} out") for m, a, b in hit[:n]]
            return "\n".join([head] + out + [f"List prices, not a quality rating. Source: rAIdar by TechniHub, {SITE_URL}"])
        if name == "ai_rules":
            js = (d.get("regulation.json") or {}).get("jurisdictions") or []
            if not js:
                return "AI rules are temporarily unavailable. See " + SITE_URL
            jid = str(args.get("jurisdiction") or "")[:24].lower()
            hit = next((j for j in js if j.get("id") == jid), None)
            if hit is None:
                return ("Jurisdictions covered: " + ", ".join(f"{_clip(j.get('id'), 24)} ({_clip(j.get('name'), 40)})" for j in js[:60])
                        + ". Call ai_rules with one of these ids. Not legal advice.")
            out = [f"- {_clip(i.get('title'), 160)} [{_clip(i.get('status'), 12)}, {_clip(i.get('date'), 10)}]"
                   + (f": {_clip(i.get('note'), 200)}" if i.get("note") else "") + (f" Source: {_clip(i.get('src'), 200)}" if i.get("src") else "")
                   for i in (hit.get("items") or [])[:25]]
            return "\n".join([f"AI rules in {_clip(hit.get('name'), 40)} (summary only, not legal advice):"] + out)
        items = (d.get("security.json") or {}).get("items") or []
        n = self._limit(args, 5, 15)
        if not items:
            return "No AI security advisories are available right now. See " + SITE_URL
        out = [f"- {_clip(i.get('id'), 40)} ({_clip(i.get('published'), 25)}, {_clip(i.get('keyword'), 40)}): "
               f"{_clip(i.get('summary'), 300)}" + (f" Source: {_clip(i.get('src'), 200)}" if i.get("src") else "")
               for i in items[:n]]
        return "\n".join(["Recent AI-related security advisories (from rAIdar):"] + out)
