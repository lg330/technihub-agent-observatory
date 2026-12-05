"""Behavioural detectors. Each returns BehavioralAlert records: a score between 0 and 1 that the
behaviour is automated, plus the evidence. Never a verdict about a person.

1. RecursiveLoopDetector   2 to 4 accounts exchanging back and forth with machine-regular timing
2. CadenceFingerprinter    per-actor timing too regular, or periodic, to be human
3. SwarmDetector           hub accounts dispatching to many workers (PageRank, out-degree, Louvain)
4. CrossChannelResolver    the same pseudonymous wallet seen in social text and on-chain (internal only)
"""
from __future__ import annotations

import re
from collections import defaultdict
from statistics import mean, median, pstdev
from typing import Iterable

import networkx as nx
import numpy as np

from observatory.core.schema import BehavioralAlert, UnifiedEvent

from .graph_builder import Edge, build_graph, collapse


def _cv(intervals: list[float]) -> float:
    """Coefficient of variation of intervals: ~0 for a metronome, around 1 or more for people."""
    if len(intervals) < 2 or mean(intervals) <= 0:
        return 1.0
    return pstdev(intervals) / mean(intervals)


def _intervals(times: list[float]) -> list[float]:
    t = sorted(times)
    return [b - a for a, b in zip(t, t[1:]) if b - a >= 0]


class RecursiveLoopDetector:
    name = "recursive_loop"

    def __init__(self, min_exchanges: int = 6, max_cv: float = 0.5, max_len: int = 4,
                 min_pair_weight: int = 2, max_cycles: int = 200_000):
        self.min_exchanges, self.max_cv, self.max_len = min_exchanges, max_cv, max_len
        self.min_pair_weight, self.max_cycles = min_pair_weight, max_cycles

    def run(self, edges: Iterable[Edge], window: str) -> list[BehavioralAlert]:
        d = collapse(build_graph(edges))
        # Back-and-forth loops repeat each hop: one-off contacts cannot form one, and on a week of data
        # they made the cycle search run for many minutes. Keep repeated pairs only, then cap the search.
        d = d.edge_subgraph([(u, v) for u, v, w in d.edges(data="weight") if w >= self.min_pair_weight])
        alerts, seen = [], set()
        for n, cycle in enumerate(nx.simple_cycles(d, length_bound=self.max_len)):
            if n >= self.max_cycles:
                break
            if len(cycle) < 2:
                continue
            key = frozenset(cycle)
            if key in seen:
                continue
            seen.add(key)
            pairs = list(zip(cycle, cycle[1:] + cycle[:1]))
            exchanges = sum(d[u][v]["weight"] for u, v in pairs)
            times = sorted(t for u, v in pairs for t in d[u][v]["times"])
            cv = _cv(_intervals(times))
            if exchanges >= self.min_exchanges and cv <= self.max_cv:
                score = round(min(1.0, exchanges / 20) * (1 - cv / self.max_cv * 0.5), 3)
                alerts.append(BehavioralAlert(detector=self.name, window=window, actor_ids=sorted(cycle), score=score,
                                              evidence={"cycle_length": len(cycle), "exchanges": exchanges,
                                                        "interval_cv": round(cv, 3),
                                                        "median_interval_s": round(median(_intervals(times)), 3)}))
        return alerts


class CadenceFingerprinter:
    name = "cadence"

    def __init__(self, min_events: int = 8):
        self.min_events = min_events

    @staticmethod
    def periodicity(times: list[float], bin_s: float = 1.0, max_bins: int = 4096) -> float:
        """Peak autocorrelation of the activity series (0..1); high for cron-like actors.
        Bins are 1 s, widened so a series never exceeds max_bins (a 7-day window at 1 s bins took
        minutes per run across thousands of actors)."""
        t = np.array(sorted(times)) - min(times)
        if len(t) and t[-1] / bin_s > max_bins:
            bin_s = float(t[-1]) / max_bins
        if len(t) < 4 or t[-1] < 4 * bin_s:
            return 0.0
        series = np.bincount((t // bin_s).astype(int)).astype(float)
        series -= series.mean()
        denom = float((series ** 2).sum())
        if denom == 0:
            return 0.0
        n = len(series)
        # Autocorrelation via FFT: O(n log n). np.correlate is O(n^2) and stalls on week-long windows.
        size = 1 << (2 * n - 1).bit_length()
        spec = np.fft.rfft(series, size)
        ac = np.fft.irfft(spec * np.conj(spec), size)[:n] / denom
        lags = ac[2:n // 2]
        return float(max(0.0, lags.max())) if lags.size else 0.0

    def run(self, edges: Iterable[Edge], window: str) -> list[BehavioralAlert]:
        by_actor: dict[str, list[float]] = defaultdict(list)
        for e in edges:
            by_actor[e.actor].append(e.ts)
        alerts = []
        for actor, times in by_actor.items():
            if len(times) < self.min_events:
                continue
            iv = _intervals(times)
            cv = _cv(iv)
            per = self.periodicity(times)
            regular = max(0.0, 1 - cv)
            score = round(max(regular, per) * min(1.0, len(times) / 30) ** 0.5, 3)
            if score >= 0.5:
                alerts.append(BehavioralAlert(detector=self.name, window=window, actor_ids=[actor], score=score,
                                              evidence={"events": len(times), "interval_cv": round(cv, 3),
                                                        "periodicity": round(per, 3), "median_interval_s": round(median(iv), 3)}))
        return alerts


class SwarmDetector:
    name = "orchestrator_swarm"

    def __init__(self, min_workers: int = 8, max_median_latency_ms: int = 5000):
        self.min_workers, self.max_latency = min_workers, max_median_latency_ms

    def run(self, edges: Iterable[Edge], window: str) -> list[BehavioralAlert]:
        edges = list(edges)
        d = collapse(build_graph(edges))
        if d.number_of_nodes() == 0:
            return []
        pr = nx.pagerank(d.reverse(copy=True), weight="weight")  # authority flows from hub to workers
        communities = nx.community.louvain_communities(d.to_undirected(), weight="weight", seed=7)
        member = {n: i for i, c in enumerate(communities) for n in c}
        alerts = []
        for hub in d.nodes:
            workers = list(d.successors(hub))
            if len(workers) < self.min_workers:
                continue
            responders = [w for w in workers if d.has_edge(w, hub)]
            lat = [x for w in responders for x in d[w][hub]["latencies"]]
            same_comm = sum(1 for w in workers if member.get(w) == member.get(hub)) / len(workers)
            fast = bool(lat) and median(lat) <= self.max_latency
            score = round(min(1.0, len(workers) / 25) * (0.5 + 0.3 * same_comm + (0.2 if fast else 0)), 3)
            if score >= 0.4:
                alerts.append(BehavioralAlert(detector=self.name, window=window, actor_ids=[hub] + sorted(workers)[:50], score=score,
                                              evidence={"workers": len(workers), "responding_workers": len(responders),
                                                        "median_response_ms": median(lat) if lat else None,
                                                        "pagerank": round(pr.get(hub, 0.0), 5), "same_community_share": round(same_comm, 3)}))
        return alerts


WALLET_TOKEN = re.compile(r"\bw_[0-9a-f]{16}\b")


class CrossChannelResolver:
    """Links a social account to on-chain activity through the same pseudonymous wallet token.
    Output stays internal (entity_clusters); it is used for scoring and never published."""

    name = "cross_channel"

    def run(self, events: Iterable[UnifiedEvent]) -> list[dict]:
        social: dict[str, set[str]] = defaultdict(set)    # wallet token -> social actor ids
        chain: dict[str, int] = defaultdict(int)          # wallet token -> on-chain event count
        for e in events:
            if e.channel in ("bluesky", "github"):
                for tok in WALLET_TOKEN.findall(e.payload_sanitized):
                    social[tok].add(e.actor_id)
            elif e.channel == "onchain_base":
                for tok in (e.actor_id, e.target_id):
                    if tok and tok.startswith("w_"):
                        chain[tok] += 1
        return [{"wallet_token": tok, "social_actors": sorted(actors), "onchain_events": chain[tok]}
                for tok, actors in social.items() if chain.get(tok)]


def run_all(edges: list[Edge], window: str) -> list[BehavioralAlert]:
    out: list[BehavioralAlert] = []
    for det in (RecursiveLoopDetector(), CadenceFingerprinter(), SwarmDetector()):
        out.extend(det.run(edges, window))
    return out
