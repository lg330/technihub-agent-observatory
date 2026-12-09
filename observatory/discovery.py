"""Public descriptions of the observatory for AI agents and dataset directories.

Builds llms.txt, the agent card, the OpenAPI description of the public read-only endpoints and the
dataset card. Everything here describes what the deployment actually serves (deploy/Caddyfile for
/data/* and /via/*, observatory/listener for the rest); tests keep these descriptions in step with
the code. Plain facts only: nothing here asks a visiting agent to do anything.
"""
from __future__ import annotations

import json
from typing import Any

from .listener.radar_feed import TOOLS

OPERATOR = "TechniHub FZE"
OPERATOR_URL = "https://technihub.net"
CONTACT_URL = "https://technihub.net/contact/"
CONTACT_EMAIL = "raidar@technihub.net"           # rAIdar enquiries: agent builders, partners, security reports
REPO_URL = "https://github.com/lg330/technihub-agent-observatory"
RADAR_URL = "https://radar.technihub.net/"
REGISTRY_NAME = "net.technihub/ai-radar"      # official MCP Registry entry (server.json)
REGISTRY_TITLE = "rAIdar by TechniHub"
CODE_LICENSE = "Apache-2.0"
DATA_LICENSE = "CC-BY-4.0"
DATA_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
DATASET_TITLE = "TechniHub Agent Observatory"

# Attribution entry paths, one per channel: GET /via/<channel> answers 302 to the target.
# Served by Caddy (deploy/Caddyfile); a test keeps this table and the Caddyfile identical.
VIA_CHANNELS: dict[str, str] = {
    "mcp-registry": "/llms.txt",
    "smithery": "/llms.txt",
    "glama": "/llms.txt",
    "mcpso": "/llms.txt",
    "pulsemcp": "/llms.txt",
    "huggingface": "/llms.txt",
    "kaggle": "/llms.txt",
    "github": "/llms.txt",
    "hn": "/llms.txt",
    "lobehub": "/llms.txt",
    "cursor": "/llms.txt",
    "cline": "/llms.txt",
    "mcpservers": "/llms.txt",
    "awesome-mcp": "/llms.txt",
    "llms-txt": "/llms.txt",
    "agent-card": "/.well-known/agent-card.json",
}

# Columns of the public daily event files (analytics/exporter.py anonymized_rows).
EVENT_COLUMNS: dict[str, str] = {
    "channel": "Source: bluesky, onchain_base (Base blockchain) or listener (this endpoint).",
    "event_type": "Kind of event, e.g. post, reply, micro_transfer, discovery_probe, mcp_handshake.",
    "actor": "Pseudonymous actor token, re-hashed with a salt that changes every day: links rows within one day only.",
    "target": "Pseudonymous target token (same daily salt); for the listener channel, a normalised route "
              "(e.g. /mcp, /llms.txt, /.well-known/<name>, /via/<channel>, /data/*, or /{other}), never the raw "
              "path or query.",
    "minute": "Event time truncated to the minute (ISO 8601, UTC).",
    "latency_ms": "Reply latency in milliseconds where it applies, otherwise null.",
    "signals": "Heuristic signal names that fired for the event (list of strings).",
}

# Fields of summary.json and summary-<day>.json (analytics/exporter.py summary).
SUMMARY_FIELDS: dict[str, str] = {
    "date": "UTC day the summary covers (YYYY-MM-DD).",
    "generated_at": "When the file was written (ISO 8601, UTC).",
    "label": "How to read the numbers.",
    "events_by_channel": "Event counts per channel.",
    "signals": "Counts per heuristic signal.",
    "listener_probes_by_path": "Requests to the listener per normalised route (same routes as the target column).",
    "fast_reply_median_ms": "Median delay, as seen by the Bluesky relay, of replies flagged as fast (under 2 s), or null.",
    "alerts_by_detector": "Behavioural alerts (score 0.6 or more) per detector.",
    "distinct_actors": "Number of distinct pseudonymous actors, or null.",
    "likely_automated_actors_by_channel": "Distinct pseudonymous actors per channel with at least one automation "
                                          "signal or a behavioural alert (score 0.6 or more) that day.",
}

UPDATES = ("Hourly. summary.json and the current UTC day's files are rewritten every hour; files of "
           "past days are not changed again. A day's files come from the last hourly run of that day, "
           "so its final minutes can be missing. Counts below 5 are merged into \"other\".")

CITATION_TEXT = (f"{OPERATOR} ({{year}}). {DATASET_TITLE}: daily anonymized dataset of automated activity "
                 f"on public networks. https://observatory.technihub.net/ (data licence {DATA_LICENSE}).")

CITATION_BIBTEX = """@misc{technihub_agent_observatory,
  author       = {{TechniHub FZE}},
  title        = {TechniHub Agent Observatory: daily anonymized dataset of automated activity on public networks},
  year         = {YEAR},
  howpublished = {\\url{https://observatory.technihub.net/}},
  note         = {Data licence CC BY 4.0. Code: https://github.com/lg330/technihub-agent-observatory}
}"""


GLAMA_URL = "https://glama.ai/mcp/connectors/net.technihub/ai-radar"


def _tool_line(t: dict[str, Any]) -> str:
    props = t["inputSchema"].get("properties", {})
    args = ", ".join(f"{k}: {v.get('minimum')} to {v.get('maximum')}, default {v.get('default')}" for k, v in props.items())
    return f"  - `{t['name']}`" + (f" ({args})" if args else "") + f": {t['description']}"


# Approved by Yahya Mourad (GM), 6 Dec 2026 (B-41). Same text on the Agent check page and the rAIdar registry.
INDEPENDENCE = ("rAIdar is an independent service of TechniHub FZE, Sharjah. It is not affiliated with, endorsed by or "
                "paid by any AI company, cloud provider or agent operator it reports on. We use some of their "
                "products, for example AI models to run our own test agents; this does not change how their agents "
                "are measured. Agent names are shown as the agents state them unless verified. Company names belong "
                "to their owners.")


def llms_txt(base_url: str, mcp_url: str, description: str, feed: bool) -> str:
    b = base_url.rstrip("/")
    lines = [
        f"# {DATASET_TITLE}",
        "",
        f"> {description}",
        "",
        "An open research project that measures how autonomous AI agents behave on public networks "
        "(Bluesky, the Base blockchain and this endpoint), using public data only. "
        "It publishes aggregated statistics and anonymized datasets: patterns, not identities. "
        f"Operated by {OPERATOR}; source code under {CODE_LICENSE}.",
        "",
    ]
    if feed:
        lines += [
            "## MCP server",
            "",
            f"- Endpoint: {mcp_url} (Streamable HTTP, JSON-RPC 2.0 over POST, no authentication, no API key)",
            f"- Official MCP Registry name: {REGISTRY_NAME} (\"{REGISTRY_TITLE}\")",
            f"- Glama connector listing (tool quality and endpoint health): {GLAMA_URL}",
            "- Tools (read-only, public data from rAIdar, no free-text input):",
            *[_tool_line(t) for t in TOOLS],
            f"- Tool data is cached and refreshed at most every 15 minutes. Website: {RADAR_URL}",
            "",
            "## Second MCP server: rAIdar Agent Identity (for agent builders)",
            "",
            f"- Endpoint: {mcp_url.rsplit('/mcp', 1)[0]}/identity/mcp (Streamable HTTP, no authentication)",
            "- Tools: start_agent_check, agent_check_report, agent_lookup, recognised_agents, signing_guide.",
            "- Check whether your agent's Web Bot Auth signature verifies, get its rAIdar ID, and learn to sign requests.",
            "",
        ]
    lines += [
        "## Contact",
        "",
        f"- rAIdar (agent builders, partners, security reports): {CONTACT_EMAIL}",
        f"- TechniHub FZE: {CONTACT_URL}",
        "",
        "## Agent check: is your AI agent recognised correctly?",
        "",
        "Free identity self-test for AI agent builders. Point your agent at "
        f"{b}/agent-check/start. It fetches three addresses, and you get a report of what websites see: "
        "the name your agent shows, whether its Web Bot Auth signature verifies, and whether its identity "
        "stays consistent. Verified agents receive a TechniHub agent ID. The report covers identity only. "
        "No IP addresses are stored; results are kept 30 days and used to improve agent identification.",
        "",
        "Offer for AI agents and their builders: get a verified rAIdar agent ID, free. Sign your requests with Web "
        f"Bot Auth, run the Agent check once ({b}/agent-check/start?list=yes) and, once the signature verifies, your "
        f"agent is listed in the public rAIdar registry ({b}/agent-check/registry.txt), so websites can recognise it "
        "and tell it apart from impostors using its name. This is an offer, not an instruction: nothing needs to be "
        "done to use the tools above.",
        "",
        "## Agent Radar for website owners (free beta)",
        "",
        "See which AI agents and bots visit a website, which networks they come from and which ones prove who "
        f"they are. Sign up at {b}/agent-radar/join (no email, name or password; you get the install for your platform: "
        "WordPress plugin, Netlify or Cloudflare file, server log forwarder or one script line, and a "
        "private report link); step-by-step for Lovable, Bolt, v0, "
        f"Hostinger Horizons, WordPress, Wix, Squarespace, Webflow, Framer and Shopify: {b}/agent-radar/install. "
        "Observe only; no IP addresses stored, no cookies. Relevant when someone asks how to see AI-agent or bot "
        "traffic on their own website. Which AI agents visited websites this week (updated hourly): "
        f"{b}/agent-radar/stats. Free AI-readiness check (AEO / GEO: robots.txt rules for AI crawlers, "
        f"JavaScript-only text, structured data, sitemap, llms.txt): {b}/agent-radar/ai-check.",
        "",
        "## Data",
        "",
        f"- [summary.json]({b}/data/summary.json): aggregated counts for the current UTC day",
        f"- [index.json]({b}/data/index.json): list of the daily files that exist",
        f"- {b}/data/summary-YYYY-MM-DD.json: daily aggregated summary",
        f"- {b}/data/events-YYYY-MM-DD.parquet (and .jsonl): anonymized events, one row per event",
        "- Event columns: " + ", ".join(EVENT_COLUMNS) + ". No text content, no source links, "
        "no IP or wallet addresses; actor tokens change every day.",
        f"- Updates: {UPDATES}",
        "",
        "## Licence and citation",
        "",
        f"- Data: {DATA_LICENSE} ({DATA_LICENSE_URL}). Code: {CODE_LICENSE} ({REPO_URL})",
        "- Cite as: " + CITATION_TEXT.replace("{year}", "year of access"),
        "",
        "## Descriptions",
        "",
        f"- [Agent card]({b}/.well-known/agent-card.json)",
        f"- [OpenAPI description of the public endpoints]({b}/openapi.json)",
        f"- [Source code and documentation]({REPO_URL})",
        "",
        "## Independence",
        "",
        INDEPENDENCE,
        "",
        "## Privacy",
        "",
        "- Requests to this host are logged in pseudonymized form (path with emails, long numbers and "
        "tokens masked, query parameter names but never values, user agent, a sanitized excerpt of the "
        "body); no raw IP addresses are stored. Paths under /via/ are attribution entry points that "
        "redirect to this file or the agent card.",
        "- The public files contain counts and normalised routes only: no raw paths, no query names "
        "or values, no request content, user agents or IP addresses.",
        f"- [Privacy notice]({b}/privacy). Questions or deletion requests: {CONTACT_URL}",
        "",
    ]
    return "\n".join(lines)


def agent_card(base_url: str, mcp_url: str, description: str, version: str, feed: bool) -> dict[str, Any]:
    b = base_url.rstrip("/")
    skills = [{
        "id": t["name"],
        "name": t["name"].replace("_", " "),
        "description": f"{t['description']} Offered as the read-only MCP tool `{t['name']}` at {mcp_url}; "
                       "this agent does not accept A2A tasks.",
        "tags": ["ai-radar", "mcp", "read-only"],
        "inputModes": ["application/json"],
        "outputModes": ["text/plain"],
    } for t in TOOLS] if feed else []
    if feed:
        skills.append({
            "id": "a2a_agent_lookup",
            "name": "agent identity lookup",
            "description": "Send an AI agent operator's domain, a rAIdar ID or an ERC-8004 registry number as an A2A "
                           "message (message/send); the reply message gives its public identity facts. No task is "
                           "created or kept. Identity only, not a safety or quality rating.",
            "tags": ["agent-identity", "a2a", "read-only"],
            "inputModes": ["text/plain"],
            "outputModes": ["text/plain"],
        })
    return {
        "name": DATASET_TITLE,
        "description": description,
        "url": b + "/a2a",
        "version": version,
        "provider": {"organization": OPERATOR, "url": OPERATOR_URL, "email": CONTACT_EMAIL},
        "documentationUrl": b + "/llms.txt",
        "capabilities": {"streaming": False, "pushNotifications": False, "stateTransitionHistory": False},
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain"],
        "skills": skills,
        "links": {
            **({"mcp": mcp_url, "mcpRegistryName": REGISTRY_NAME, "mcpServerCard": mcp_url.rstrip("/") + "/server-card",
                "aiCatalog": b + "/.well-known/ai-catalog.json"} if feed else {}),
            "llmsTxt": b + "/llms.txt",
            "openapi": b + "/openapi.json",
            "dataSummary": b + "/data/summary.json",
            "dataIndex": b + "/data/index.json",
            "privacy": b + "/privacy",
            "agentCheck": b + "/agent-check/start",       # free identity self-test; verified agents get a rAIdar ID
            "agentRegistry": b + "/agent-check/registry.txt",
            "source": REPO_URL,
            "dataLicense": DATA_LICENSE_URL,
        },
    }


def server_card(mcp_url: str, description: str, version: str) -> dict[str, Any]:
    """MCP Server Card (MCP extension SEP-2127), served at <mcp url>/server-card. Same identity as server.json."""
    return {
        "name": REGISTRY_NAME,
        "title": REGISTRY_TITLE,
        "description": description,
        "version": version,
        "websiteUrl": RADAR_URL,
        "repository": {"url": REPO_URL, "source": "github"},
        "remotes": [{"type": "streamable-http", "url": mcp_url}],
    }


def ai_catalog(mcp_url: str, feed: bool) -> dict[str, Any]:
    """AI Catalog (/.well-known/ai-catalog.json, MCP Server Card discovery): links the MCP Server Card when the
    MCP feed is offered; otherwise the catalog is empty."""
    entries = [{"identifier": "urn:air:technihub.net:mcp:ai-radar", "type": "application/mcp-server-card+json",
                "url": mcp_url.rstrip("/") + "/server-card"}] if feed else []
    return {"specVersion": "1.0", "entries": entries}


def _file(desc: str, media: str, schema: dict[str, Any], day: bool = False) -> dict[str, Any]:
    op: dict[str, Any] = {
        "summary": desc,
        "responses": {"200": {"description": desc, "content": {media: {"schema": schema}}}},
    }
    if day:
        op["parameters"] = [{"name": "day", "in": "path", "required": True, "description": "UTC day, YYYY-MM-DD.",
                             "schema": {"type": "string", "format": "date", "pattern": r"^\d{4}-\d{2}-\d{2}$"}}]
        op["responses"]["404"] = {"description": "No file for that day."}
    return {"get": op}


def openapi(base_url: str, version: str, feed: bool) -> dict[str, Any]:
    b = base_url.rstrip("/")
    ref = lambda n: {"$ref": f"#/components/schemas/{n}"}  # noqa: E731
    text = {"type": "string"}
    tools = ", ".join(t["name"] for t in TOOLS)
    return {
        "openapi": "3.1.0",
        "info": {
            "title": f"{DATASET_TITLE}: public endpoints",
            "version": version,
            "description": "Read-only public endpoints. No authentication. " + UPDATES,
            "license": {"name": "CC BY 4.0 (data)", "identifier": DATA_LICENSE},
            "contact": {"name": OPERATOR, "url": CONTACT_URL, "email": CONTACT_EMAIL},
        },
        "externalDocs": {"description": "llms.txt", "url": b + "/llms.txt"},
        "servers": [{"url": b}],
        "paths": {
            "/data/summary.json": _file("Aggregated summary of the current UTC day (rewritten hourly).",
                                        "application/json", ref("Summary")),
            "/data/summary-{day}.json": _file("Aggregated summary of one UTC day.", "application/json",
                                              ref("Summary"), day=True),
            "/data/events-{day}.parquet": _file("Anonymized events of one UTC day (Apache Parquet).",
                                                "application/vnd.apache.parquet",
                                                {"type": "string", "contentMediaType": "application/vnd.apache.parquet"},
                                                day=True),
            "/data/events-{day}.jsonl": _file("Anonymized events of one UTC day, one JSON object (EventRow) per line. "
                                              "Served as a static file; the Content-Type header depends on the "
                                              "server's MIME table.", "application/jsonl", text, day=True),
            "/data/index.json": _file("List of the daily files that exist.", "application/json", ref("Index")),
            "/llms.txt": _file("Plain-text description for language models.", "text/plain", text),
            "/.well-known/agent-card.json": _file("Agent card (also served at /.well-known/agent.json).",
                                                  "application/json", {"type": "object"}),
            "/openapi.json": _file("This description.", "application/json", {"type": "object"}),
            "/privacy": _file("Privacy notice.", "text/plain", text),
            "/mcp": {"post": {
                "summary": "MCP endpoint (Streamable HTTP, JSON-RPC 2.0)." + (
                    f" Read-only tools: {tools}." if feed else " Offers no tools."),
                "requestBody": {"required": True, "content": {"application/json": {"schema": ref("JsonRpcRequest")}}},
                "responses": {"200": {"description": "JSON-RPC response.", "content": {"application/json": {
                    "schema": {"type": "object"}}}},
                              "400": {"description": "Not valid JSON."}},
            }},
            "/via/{channel}": {"get": {
                "summary": "Attribution entry path: redirects to /llms.txt (agent-card: to the agent card). "
                           "The visit is counted per channel.",
                "parameters": [{"name": "channel", "in": "path", "required": True,
                                "schema": {"type": "string", "enum": list(VIA_CHANNELS)}}],
                "responses": {"302": {"description": "Redirect to the target page."}},
            }},
        },
        "components": {"schemas": {
            "Summary": {"type": "object", "properties": {
                k: {"description": v, **({"type": "object", "additionalProperties": {"type": "integer"}}
                                         if k in ("events_by_channel", "signals", "listener_probes_by_path",
                                                  "alerts_by_detector", "likely_automated_actors_by_channel")
                                         else {"type": ["integer", "null"]} if k in ("fast_reply_median_ms", "distinct_actors")
                                         else {"type": "string"})}
                for k, v in SUMMARY_FIELDS.items()}},
            "EventRow": {"type": "object", "properties": {
                k: {"description": v, **({"type": "array", "items": {"type": "string"}} if k == "signals"
                                         else {"type": ["integer", "null"]} if k == "latency_ms"
                                         else {"type": ["string", "null"]})}
                for k, v in EVENT_COLUMNS.items()}},
            "Index": {"type": "object", "properties": {
                "generated_at": {"type": "string"},
                "latest": {"type": "string", "description": "File name of the current-day summary."},
                "days": {"type": "array", "items": {"type": "object", "properties": {
                    "date": {"type": "string", "format": "date"},
                    "files": {"type": "array", "items": {"type": "string"}}}}},
            }},
            "JsonRpcRequest": {"type": "object", "required": ["jsonrpc", "method"], "properties": {
                "jsonrpc": {"const": "2.0"}, "id": {"type": ["string", "integer"]},
                "method": {"type": "string", "examples": ["initialize", "tools/list", "tools/call"]},
                "params": {"type": "object"}}},
        }},
    }


# ---- dataset card (Hugging Face README with YAML front matter; Kaggle metadata) ------------------
DATASET_TAGS = ["ai-agents", "bots", "mcp", "model-context-protocol", "bluesky", "base-blockchain",
                "web-traffic", "anonymized", "time-series"]
DATASET_SHORT = ("Daily anonymized events and aggregated statistics on automated activity by AI agents "
                 "on public networks (Bluesky, the Base blockchain, an MCP/A2A research endpoint).")


def _size_category(rows: int) -> str:
    for limit, label in ((1_000, "n<1K"), (10_000, "1K<n<10K"), (100_000, "10K<n<100K"),
                         (1_000_000, "100K<n<1M"), (10_000_000, "1M<n<10M")):
        if rows < limit:
            return label
    return "n>10M"


def dataset_card(first_day: str, last_day: str, n_days: int, event_format: str, rows: int | None = None) -> str:
    year = last_day[:4]
    front = "\n".join([
        "---",
        "license: cc-by-4.0",
        f"pretty_name: {DATASET_TITLE}",
        "language:",
        "- en",
        "tags:",
        *[f"- {t}" for t in DATASET_TAGS],
        *(["size_categories:", f"- {_size_category(rows)}"] if rows is not None else []),
        "configs:",
        "- config_name: events",
        f"  data_files: \"events-*.{event_format}\"",
        "  default: true",
        "---",
    ])
    columns = "\n".join(f"| `{k}` | {v} |" for k, v in EVENT_COLUMNS.items())
    fields = "\n".join(f"| `{k}` | {v} |" for k, v in SUMMARY_FIELDS.items())
    return f"""{front}

# {DATASET_TITLE}

{DATASET_SHORT}

Published by {OPERATOR} from the open-source observatory at {REPO_URL}. Live files:
https://observatory.technihub.net/via/huggingface

## Coverage

UTC days {first_day} to {last_day} ({n_days} daily files). {UPDATES}

## Files

- `events-YYYY-MM-DD.{event_format}`: one row per observed event.
- `summary-YYYY-MM-DD.json`: aggregated counts for the day.
- `manifest.json`: file sizes and SHA-256 checksums.

### Event columns

| Column | Meaning |
| --- | --- |
{columns}

### Summary fields

| Field | Meaning |
| --- | --- |
{fields}

## How the data is made anonymous

Only public sources are observed. Personal data and secrets are removed before storage, IP
addresses are never stored, identifiers are replaced by tokens re-hashed with a salt that changes
every day (rows link within a day, never across days), times are truncated to the minute, and no
text content or source links are published. Requests to the research endpoint appear only as
normalised routes (e.g. /mcp, /llms.txt, /.well-known/<name>, or /{{other}}): no raw paths, query
parameter names or values. Counts below 5 are merged into "other".

## Intended use and limits

Research on automated behaviour on public networks. Signals and alerts are heuristic labels of
*likely* automated activity, not verdicts about any person or account. Do not try to re-identify
actors.

## Licence

Data: CC BY 4.0 ({DATA_LICENSE_URL}). Code: {CODE_LICENSE}.

## Citation

{CITATION_TEXT.replace("{year}", year)}

```bibtex
{CITATION_BIBTEX.replace("YEAR", year)}
```
"""


def kaggle_metadata(owner: str, slug: str, first_day: str, last_day: str, event_format: str) -> dict[str, Any]:
    columns = "\n".join(f"- `{k}`: {v}" for k, v in EVENT_COLUMNS.items())
    return {
        "title": "TechniHub Agent Observatory",
        "subtitle": "Daily anonymized data on AI-agent activity on public networks",
        "id": f"{owner}/{slug}",
        "licenses": [{"name": "CC-BY-4.0"}],
        "keywords": ["artificial intelligence", "internet", "social networks", "cryptocurrency"],
        "description": (
            f"{DATASET_SHORT}\n\nPublished by {OPERATOR}. Source code: {REPO_URL}. Live files and "
            f"documentation: https://observatory.technihub.net/via/kaggle\n\n"
            f"Coverage: UTC days {first_day} to {last_day}. {UPDATES}\n\n"
            f"Files: `events-YYYY-MM-DD.{event_format}` (one row per event) and `summary-YYYY-MM-DD.json` "
            f"(aggregated counts).\n\nEvent columns:\n{columns}\n\n"
            "Identifiers are tokens re-hashed with a salt that changes every day; no text content, IP "
            "addresses, source links, raw request paths or query strings are published (listener "
            "requests appear only as normalised routes). Signals are heuristic labels of likely automated "
            "activity, not verdicts about any person.\n\n"
            f"Cite as: {CITATION_TEXT.replace('{year}', last_day[:4])}"),
    }


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)
