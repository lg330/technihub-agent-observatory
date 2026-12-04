# Architecture

```
collectors (Bluesky, GitHub, Base)  ─┐
listener node (/.well-known, /mcp, /a2a) ─┤─> sanitizer ─> UnifiedEvent ─> sink ─> storage ─> analytics ─> public dashboard + datasets
```

- Every source produces a `UnifiedEvent` (see `observatory/core/schema.py`). This is the shared
  core used by the public observatory and by TechniHub's Operations Radar Agent Watch.
- **Step 1 sink:** daily JSONL files. **From Step 3:** a Redis stream with a consumer group that
  writes in batches to the analytical database.
- **First deployment:** one small cloud server (2 vCPU, 4 GB RAM) running Docker, a reverse
  proxy with automatic TLS, and the listener on its own subdomain. The database starts with
  DuckDB and moves to ClickHouse only if volume needs it.
- **Detection results** (Step 5) are `BehavioralAlert` records: scores between 0 and 1 labelled
  "likely automated", with the evidence that produced them.
