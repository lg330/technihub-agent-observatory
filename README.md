# TechniHub Agent Observatory

An open research observatory that watches how autonomous AI agents behave on public networks, using
only public data and without breaking encryption or any platform's terms of service.

It is run by [TechniHub](https://technihub.net) as a companion to the
[AI Radar](https://radar.technihub.net).

## What it observes

| Channel | Source | Signals |
| --- | --- | --- |
| Social and code | Bluesky public feed (Jetstream), GitHub public events | sub-second reply chains, bot swarms, prompt artifacts |
| On-chain | Base network, public RPC | agent registry calls, high-frequency micro-transfers, text memos in calldata |
| Listener node | This project's own public endpoint | agents fetching `/.well-known/agent.json`, MCP and A2A handshakes |

## Principles

- **Public data only.** No private messages, no scraping behind logins, no breaking encryption.
- **Sanitize before storage.** Every payload passes through `observatory/core/sanitizer.py`.
  E-mail addresses, phone numbers, IDs, card numbers, IBANs, API keys, tokens, private keys and
  IP addresses are removed before anything is written.
- **Pseudonyms, not people.** IP addresses become daily-rotating tokens. Wallet addresses in text
  become salted tokens. Raw IP addresses are never stored.
- **Honour deletions.** Content deleted at the source is deleted here too.
- **Publish patterns, not identities.** Public output is aggregated statistics and anonymized
  datasets. Results are scores labelled "likely automated", never verdicts about a person.
- **Honest listener.** The listener node says what it is in its Agent Card, MCP server info and
  `llms.txt`. It offers no tools or data and never echoes input back.

See [docs/PRIVACY.md](docs/PRIVACY.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and
[SECURITY.md](SECURITY.md).

## Status

| Step | Module | State |
| --- | --- | --- |
| 1 | Unified Event Schema, sanitizer, listener node | done, tested |
| 3 | Storage pipeline: Redis stream, consumer group, DuckDB (ClickHouse optional), Docker Compose | done, tested with a simulated stream |
| 2 | Bluesky collector: Jetstream, heuristic signals, deletions forwarded, cursor checkpoint | done, tested with sample messages |
| 4 | On-chain indexer (Base): micro-transfers, x402-style USDC payments, repeated pairs, calldata memos, watchlist | done, tested with sample blocks |
| 5 | Behavioural analytics (loops, cadence, swarms, cross-channel links kept internal), hourly alerts, daily public summary and anonymized dataset | done, tested with synthetic graphs |
| 6 | Agent activity panel on the AI Radar, reading `/data/summary.json` | after the server is live |

## Layout

```
observatory/core/       schema.py, schema.sql, sanitizer.py, sinks.py
observatory/listener/   core.py (framework-free logic), app.py (FastAPI)
collectors/bluesky/     Step 2
collectors/onchain/     Step 4
processor/              Step 3 stream consumer
analytics/              Step 5 graph builder, detectors, exporter
dashboard/              Step 5 public dashboard
deploy/                 container files
tests/
docs/
```

## Run the tests

```
pip install -r requirements.txt
python -m pytest
```

## Deploy (one server)

```
cp .env.example .env                       # salts, public URL
export OBSERVATORY_LISTENER_HOST=listener.example.org
docker compose -f deploy/docker-compose.yml up -d --build
# heavier database later: docker compose -f deploy/docker-compose.yml --profile clickhouse up -d
```

Only the reverse proxy (ports 80 and 443) is reachable from outside. Redis, the processor and the
database sit on an internal network with no internet access.

## Run the listener locally

```
cp .env.example .env   # set the two salts to long random strings
export $(grep -v '^#' .env | xargs)
uvicorn observatory.listener.app:app --port 8080
```
