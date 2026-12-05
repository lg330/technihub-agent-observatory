# Privacy

## What each channel stores

| Channel | Stored | Never stored |
| --- | --- | --- |
| Listener node | time, method, path with email addresses, runs of 6+ digits and opaque tokens masked (`{email}`, `{n}`, `{token}`; 200 characters at most), query parameter *names* (masked, 20 at most; a query part without `=` is kept only as the placeholder `{bare}`), user agent, a few content headers, sanitized body excerpt (500 characters at most), daily IP token | raw IP address, query values, full bodies, cookies, authorization headers |
| Bluesky | DID of the author and parent, timing, sanitized post excerpt, record URI (to honour deletions) | deleted posts (removed when the deletion arrives) |
| GitHub | public actor login, event type, repository, timing | email addresses in commits (redacted) |
| On-chain | pseudonymized wallet tokens, contract, timing, sanitized memo | raw wallet addresses in published data |

## What is published

The public files under `/data/` (CC BY 4.0) contain:

- `summary*.json`: counts per channel, signal, detector and listener route; cells below 5 are merged
  into "other".
- `events-<day>.jsonl` / `.parquet`: one row per event with the columns channel, event_type, actor and
  target (tokens re-hashed with a salt that changes every day), minute, latency_ms and signals.
  For the listener, `target` is a normalised route only: `/`, a known page (`/mcp`, `/llms.txt`,
  `/openapi.json`, ...), `/.well-known/<registered name>`, `/via/<channel>`, `/data/*`,
  `/<known segment>/*`, or `/{other}` for anything else.

Never published: raw request paths, query parameter names or values, request bodies, user agents,
headers, IP addresses or wallet addresses. The exporter applies the path masking again before it
normalises routes, and `scripts/remask_public_exports.py` rewrites files exported by older versions.

## Retention

Raw events are deleted after 30 days. Aggregated statistics and anonymized datasets may be
kept and published.

## Linking accounts across channels

Linking a social account to a wallet or endpoint can identify a person. Such links are kept only
inside the analysis database, are used only to score automated behaviour, and are never
published.

## Requests

Questions and deletion requests: https://technihub.net/contact/
