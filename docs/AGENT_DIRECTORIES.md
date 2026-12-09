# Agent directory listings

Ready-to-submit texts for listing the observatory's MCP server and dataset. Nothing here has been
submitted; each listing needs a person with an account on that site. Every listing links to its
own attribution entry path, `https://observatory.technihub.net/via/<channel>`, which answers 302 to `/llms.txt` (or, for
`agent-card`, to the agent card). Visits are then counted per channel from the path alone, because
query values are never stored. The MCP endpoint itself is always given directly (https://mcp.technihub.net/mcp), never
through a redirect.

| Channel | Entry path |
| --- | --- |
| mcp-registry | https://observatory.technihub.net/via/mcp-registry |
| smithery | https://observatory.technihub.net/via/smithery |
| glama | https://observatory.technihub.net/via/glama |
| mcpso | https://observatory.technihub.net/via/mcpso |
| pulsemcp | https://observatory.technihub.net/via/pulsemcp |
| huggingface | https://observatory.technihub.net/via/huggingface |
| kaggle | https://observatory.technihub.net/via/kaggle |
| github | https://observatory.technihub.net/via/github |
| hn | https://observatory.technihub.net/via/hn |
| lobehub | https://observatory.technihub.net/via/lobehub |
| cursor | https://observatory.technihub.net/via/cursor |
| cline | https://observatory.technihub.net/via/cline |
| mcpservers | https://observatory.technihub.net/via/mcpservers |
| awesome-mcp | https://observatory.technihub.net/via/awesome-mcp |
| llms-txt | https://observatory.technihub.net/via/llms-txt |
| agent-card | https://observatory.technihub.net/via/agent-card |

## Long description

rAIdar by TechniHub is a free, read-only remote MCP server run by TechniHub FZE as part of the open-source TechniHub Agent Observatory. It has seven tools: `ai_service_status` (is ChatGPT, Claude, Gemini, Le Chat or DeepSeek down right now, from checks every 15 minutes), `ai_reliability_ranking` (this month's reliability ranking of AI chat services), `new_ai_models` (models added in the last two weeks with list prices), `ai_rules` (AI laws and rules by jurisdiction, with sources), `radar_outlook` (today's one-word AI outlook), `radar_recent_changes` (the latest tracked changes to AI models, services, outages and rules) and `ai_security_advisories` (recent public security advisories related to AI software). No account, API key or free-text input; data refreshes at most every 15 minutes. The endpoint is also a research sensor: requests are logged in pseudonymized form (no raw IP addresses) and only aggregated, anonymized statistics are published, under CC BY 4.0. The same host offers a free Agent check for AI agent builders (https://observatory.technihub.net/agent-check/start): an identity self-test that reports the name an agent shows, whether its Web Bot Auth signature verifies and whether its identity stays consistent; verified agents receive a TechniHub agent ID.

## Smithery

| Field | Value |
| --- | --- |
| Name | rAIdar by TechniHub |
| Short description | Remote read-only MCP: is ChatGPT or Claude down, AI reliability ranking, new models and prices, AI rules, AI security advisories. No auth. |
| Tags | ai-news, ai-security, security-advisories, cve, llm, ai-agents, research, open-data, remote, read-only, no-auth |
| MCP endpoint (Streamable HTTP, no auth) | https://mcp.technihub.net/mcp |
| Website / homepage | https://observatory.technihub.net/via/smithery |
| Source code | https://github.com/lg330/technihub-agent-observatory |
| Licence | Apache-2.0 (code), CC BY 4.0 (data) |
| Type | Remote (URL) server, no configuration |

Long description: use the text under "Long description" above.

## Glama

| Field | Value |
| --- | --- |
| Name | rAIdar by TechniHub |
| Short description | Remote read-only MCP: is ChatGPT or Claude down, AI reliability ranking, new models and prices, AI rules, AI security advisories. No auth. |
| Tags | ai-news, ai-security, security-advisories, cve, llm, ai-agents, research, open-data, remote, read-only, no-auth |
| MCP endpoint (Streamable HTTP, no auth) | https://mcp.technihub.net/mcp |
| Website / homepage | https://observatory.technihub.net/via/glama |
| Source code | https://github.com/lg330/technihub-agent-observatory |
| Licence | Apache-2.0 (code), CC BY 4.0 (data) |
| Repository to index | https://github.com/lg330/technihub-agent-observatory |

Long description: use the text under "Long description" above.

## mcp.so

| Field | Value |
| --- | --- |
| Name | rAIdar by TechniHub |
| Short description | Remote read-only MCP: is ChatGPT or Claude down, AI reliability ranking, new models and prices, AI rules, AI security advisories. No auth. |
| Tags | ai-news, ai-security, security-advisories, cve, llm, ai-agents, research, open-data, remote, read-only, no-auth |
| MCP endpoint (Streamable HTTP, no auth) | https://mcp.technihub.net/mcp |
| Website / homepage | https://observatory.technihub.net/via/mcpso |
| Source code | https://github.com/lg330/technihub-agent-observatory |
| Licence | Apache-2.0 (code), CC BY 4.0 (data) |

Long description: use the text under "Long description" above.

## PulseMCP

| Field | Value |
| --- | --- |
| Name | rAIdar by TechniHub |
| Short description | Remote read-only MCP: is ChatGPT or Claude down, AI reliability ranking, new models and prices, AI rules, AI security advisories. No auth. |
| Tags | ai-news, ai-security, security-advisories, cve, llm, ai-agents, research, open-data, remote, read-only, no-auth |
| MCP endpoint (Streamable HTTP, no auth) | https://mcp.technihub.net/mcp |
| Website / homepage | https://observatory.technihub.net/via/pulsemcp |
| Source code | https://github.com/lg330/technihub-agent-observatory |
| Licence | Apache-2.0 (code), CC BY 4.0 (data) |
| Official MCP Registry name | net.technihub/ai-radar |

Long description: use the text under "Long description" above.

## awesome-mcp-servers (pull request line)

For https://github.com/punkpeye/awesome-mcp-servers, section "Security" (or "Search & Data
Extraction"), keeping the list's alphabetical order and legend (Python, cloud service):

```
- [lg330/technihub-agent-observatory](https://github.com/lg330/technihub-agent-observatory) 🐍 ☁️ - Read-only remote MCP server (https://mcp.technihub.net/mcp): today's AI outlook, recent AI model and service changes, and AI-related security advisories. No auth.
```

Pull request title: `Add rAIdar by TechniHub (read-only AI news and AI security advisories)`.

## More MCP directories

Same name, short description, tags, endpoint, source and licence as the Smithery table above; only the
homepage changes.

| Directory | How it is submitted | Homepage to give |
| --- | --- | --- |
| LobeHub MCP marketplace | Submit form on the site (sign-in) | https://observatory.technihub.net/via/lobehub |
| Cursor directory | Submit form on the site (sign-in) | https://observatory.technihub.net/via/cursor |
| Cline MCP marketplace | Issue in the marketplace's GitHub repository, with the repository link and a 400x400 PNG logo | https://observatory.technihub.net/via/cline |
| mcpservers.org | Submit form on the site | https://observatory.technihub.net/via/mcpservers |
| Other "awesome" MCP lists | Pull request with the line above | https://observatory.technihub.net/via/awesome-mcp |

## Official MCP Registry

Listed as `net.technihub/ai-radar`. The repository's `server.json` mirrors that entry and sets
`websiteUrl` to `https://observatory.technihub.net/via/mcp-registry`; publishing it requires the registry publisher tool and
the domain verification already in place, and a new version number.

## Other channels

- GitHub: the repository README links to `https://observatory.technihub.net/via/github`.
- Hacker News (Show HN): title `Show HN: An open observatory of how AI agents behave on public
  networks`, URL `https://observatory.technihub.net/via/hn`.
- llms.txt directories: submit `https://observatory.technihub.net/via/llms-txt`.
- Agent-card (A2A) directories: submit `https://observatory.technihub.net/via/agent-card`.

## Hugging Face dataset card

`scripts/export_dataset.py` writes this card as `README.md` with the real dates, day count and
row count filled in (shown here with placeholders). Upload the whole output folder to a dataset
repository, e.g. `huggingface-cli upload <org>/technihub-agent-observatory ./dataset-out --repo-type dataset`.

<!-- hf-card:start -->
````markdown
---
license: cc-by-4.0
pretty_name: TechniHub Agent Observatory
language:
- en
tags:
- ai-agents
- bots
- mcp
- model-context-protocol
- bluesky
- base-blockchain
- web-traffic
- anonymized
- time-series
configs:
- config_name: events
  data_files: "events-*.parquet"
  default: true
---

# TechniHub Agent Observatory

Daily anonymized events and aggregated statistics on automated activity by AI agents on public networks (Bluesky, the Base blockchain, an MCP/A2A research endpoint).

Published by TechniHub FZE from the open-source observatory at https://github.com/lg330/technihub-agent-observatory. Live files:
https://observatory.technihub.net/via/huggingface

## Coverage

UTC days YYYY-MM-DD to YYYY-MM-DD (0 daily files). Hourly. summary.json and the current UTC day's files are rewritten every hour; files of past days are not changed again. A day's files come from the last hourly run of that day, so its final minutes can be missing. Counts below 5 are merged into "other".

## Files

- `events-YYYY-MM-DD.parquet`: one row per observed event.
- `summary-YYYY-MM-DD.json`: aggregated counts for the day.
- `manifest.json`: file sizes and SHA-256 checksums.

### Event columns

| Column | Meaning |
| --- | --- |
| `channel` | Source: bluesky, onchain_base (Base blockchain) or listener (this endpoint). |
| `event_type` | Kind of event, e.g. post, reply, micro_transfer, discovery_probe, mcp_handshake. |
| `actor` | Pseudonymous actor token, re-hashed with a salt that changes every day: links rows within one day only. |
| `target` | Pseudonymous target token (same daily salt); for the listener channel, a normalised route (e.g. /mcp, /llms.txt, /.well-known/<name>, /via/<channel>, /data/*, or /{other}), never the raw path or query. |
| `minute` | Event time truncated to the minute (ISO 8601, UTC). |
| `latency_ms` | Reply latency in milliseconds where it applies, otherwise null. |
| `signals` | Heuristic signal names that fired for the event (list of strings). |

### Summary fields

| Field | Meaning |
| --- | --- |
| `date` | UTC day the summary covers (YYYY-MM-DD). |
| `generated_at` | When the file was written (ISO 8601, UTC). |
| `label` | How to read the numbers. |
| `events_by_channel` | Event counts per channel. |
| `signals` | Counts per heuristic signal. |
| `listener_probes_by_path` | Requests to the listener per normalised route (same routes as the target column). |
| `fast_reply_median_ms` | Median delay, as seen by the Bluesky relay, of replies flagged as fast (under 2 s), or null. |
| `alerts_by_detector` | Behavioural alerts (score 0.6 or more) per detector. |
| `distinct_actors` | Number of distinct pseudonymous actors, or null. |
| `likely_automated_actors_by_channel` | Distinct pseudonymous actors per channel with at least one automation signal or a behavioural alert (score 0.6 or more) that day. |

## How the data is made anonymous

Only public sources are observed. Personal data and secrets are removed before storage, IP
addresses are never stored, identifiers are replaced by tokens re-hashed with a salt that changes
every day (rows link within a day, never across days), times are truncated to the minute, and no
text content or source links are published. Requests to the research endpoint appear only as
normalised routes (e.g. /mcp, /llms.txt, /.well-known/<name>, or /{other}): no raw paths, query
parameter names or values. Counts below 5 are merged into "other".

## Intended use and limits

Research on automated behaviour on public networks. Signals and alerts are heuristic labels of
*likely* automated activity, not verdicts about any person or account. Do not try to re-identify
actors.

## Licence

Data: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Code: Apache-2.0.

## Citation

TechniHub FZE (YYYY). TechniHub Agent Observatory: daily anonymized dataset of automated activity on public networks. https://observatory.technihub.net/ (data licence CC-BY-4.0).

```bibtex
@misc{technihub_agent_observatory,
  author       = {{TechniHub FZE}},
  title        = {TechniHub Agent Observatory: daily anonymized dataset of automated activity on public networks},
  year         = {YYYY},
  howpublished = {\url{https://observatory.technihub.net/}},
  note         = {Data licence CC BY 4.0. Code: https://github.com/lg330/technihub-agent-observatory}
}
```
````
<!-- hf-card:end -->

## Kaggle dataset description

The same script writes `dataset-metadata.json` for the Kaggle command-line tool
(`kaggle datasets create -p ./dataset-out`, later `kaggle datasets version -p ./dataset-out -m "..."`).
Pass `--kaggle-owner <user>` so the `id` is right. Title: `TechniHub Agent Observatory`. Subtitle:
`Daily anonymized data on AI-agent activity on public networks`. Description (placeholders filled in by the script):

<!-- kaggle-description:start -->
````markdown
Daily anonymized events and aggregated statistics on automated activity by AI agents on public networks (Bluesky, the Base blockchain, an MCP/A2A research endpoint).

Published by TechniHub FZE. Source code: https://github.com/lg330/technihub-agent-observatory. Live files and documentation: https://observatory.technihub.net/via/kaggle

Coverage: UTC days YYYY-MM-DD to YYYY-MM-DD. Hourly. summary.json and the current UTC day's files are rewritten every hour; files of past days are not changed again. A day's files come from the last hourly run of that day, so its final minutes can be missing. Counts below 5 are merged into "other".

Files: `events-YYYY-MM-DD.parquet` (one row per event) and `summary-YYYY-MM-DD.json` (aggregated counts).

Event columns:
- `channel`: Source: bluesky, onchain_base (Base blockchain) or listener (this endpoint).
- `event_type`: Kind of event, e.g. post, reply, micro_transfer, discovery_probe, mcp_handshake.
- `actor`: Pseudonymous actor token, re-hashed with a salt that changes every day: links rows within one day only.
- `target`: Pseudonymous target token (same daily salt); for the listener channel, a normalised route (e.g. /mcp, /llms.txt, /.well-known/<name>, /via/<channel>, /data/*, or /{other}), never the raw path or query.
- `minute`: Event time truncated to the minute (ISO 8601, UTC).
- `latency_ms`: Reply latency in milliseconds where it applies, otherwise null.
- `signals`: Heuristic signal names that fired for the event (list of strings).

Identifiers are tokens re-hashed with a salt that changes every day; no text content, IP addresses, source links, raw request paths or query strings are published (listener requests appear only as normalised routes). Signals are heuristic labels of likely automated activity, not verdicts about any person.

Cite as: TechniHub FZE (YYYY). TechniHub Agent Observatory: daily anonymized dataset of automated activity on public networks. https://observatory.technihub.net/ (data licence CC-BY-4.0).
````
<!-- kaggle-description:end -->
