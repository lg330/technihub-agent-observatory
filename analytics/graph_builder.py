"""Builds interaction graphs over sliding windows (1h, 24h, 7d) from the edges table."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

import networkx as nx

WINDOWS = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7)}


@dataclass(frozen=True)
class Edge:
    actor: str
    target: str
    channel: str
    event_type: str
    ts: float            # epoch seconds
    latency_ms: int | None = None


def fetch_edges(con, window: str, now: datetime | None = None, limit: int | None = None) -> list[Edge]:
    """Read edges for a window from DuckDB (or any DB-API connection with the same table).

    limit: keep only the newest `limit` edges of the window, so memory stays bounded as traffic grows."""
    since = (now or datetime.now(timezone.utc)) - WINDOWS[window]
    sql = 'SELECT actor_id, target_id, channel, event_type, epoch("timestamp"), latency_ms FROM edges WHERE "timestamp" >= ?'
    if limit:
        sql += f' ORDER BY "timestamp" DESC LIMIT {int(limit)}'
    rows = con.execute(sql, [since]).fetchall()
    if limit:
        rows.reverse()                                     # oldest first, as without a limit
    return [Edge(r[0], r[1], r[2], r[3], float(r[4]), r[5]) for r in rows]


def build_graph(edges: Iterable[Edge]) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for e in edges:
        g.add_edge(e.actor, e.target, channel=e.channel, event_type=e.event_type, ts=e.ts, latency_ms=e.latency_ms)
    return g


def collapse(g: nx.MultiDiGraph) -> nx.DiGraph:
    """Weighted simple graph: weight = number of interactions, times = sorted timestamps."""
    d = nx.DiGraph()
    for u, v, data in g.edges(data=True):
        if d.has_edge(u, v):
            d[u][v]["weight"] += 1
            d[u][v]["times"].append(data["ts"])
            if data.get("latency_ms") is not None:
                d[u][v]["latencies"].append(data["latency_ms"])
        else:
            d.add_edge(u, v, weight=1, times=[data["ts"]],
                       latencies=[data["latency_ms"]] if data.get("latency_ms") is not None else [])
    for _, _, data in d.edges(data=True):
        data["times"].sort()
    return d
