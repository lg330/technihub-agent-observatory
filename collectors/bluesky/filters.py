"""Heuristic agent filtering for Bluesky Jetstream messages (pure functions, no network).

A post is kept only when at least one signal fires. Signals are evidence, not verdicts: the
analytics stage combines them over time before anything is labelled "likely automated".
"""
from __future__ import annotations

import re
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from observatory.core.sanitizer import Sanitizer
from observatory.core.schema import Channel, EventType, UnifiedEvent

POST_COLLECTION = "app.bsky.feed.post"
ID_NS = uuid.UUID("6f1c2b1e-8f0a-4c55-9a51-0b7e5d9c3a10")  # stable ids: a replayed message maps to the same event


def stable_id(*parts: str) -> str:
    return str(uuid.uuid5(ID_NS, "|".join(parts)))
FAST_REPLY_MS = 2000
RAPID_PAIR_WINDOW_S = 60
RAPID_PAIR_COUNT = 3

AGENT_URL = re.compile(r"(?i)(/\.well-known/agent(?:-card)?\.json|/\.well-known/mcp|\bmcp://|/mcp\b|/a2a\b|\bllms\.txt\b)")
EVM_ADDR = re.compile(r"\b0x[a-fA-F0-9]{40}\b")
SOL_ADDR = re.compile(r"(?i)\b(?:sol(?:ana)?|wallet|address)\W{0,10}([1-9A-HJ-NP-Za-km-z]{32,44})\b")
SELF_DECLARED = re.compile(r"(?i)\b(as an ai(?: language model)?|i am an? (?:ai|autonomous) agent|this (?:post|reply) was (?:generated|written) by (?:an )?ai|\[(?:ai|bot|agent)\]|#aiagent|#autonomousagent)\b")
PROMPT_ARTIFACT = re.compile(r"(?i)(<\|(?:im_start|im_end|endoftext|assistant|user)\|>|</s>|\{\{\s*\w+\s*\}\}|^\s*(?:system|assistant|user)\s*:|\bignore (?:all )?previous instructions\b|```json)", re.M)
JSON_LIKE = re.compile(r'^\s*\{\s*"[\w-]+"\s*:', re.S)


def did_from_uri(uri: Optional[str]) -> Optional[str]:
    if uri and uri.startswith("at://"):
        return uri[5:].split("/", 1)[0] or None
    return None


def post_uri(did: str, rkey: str) -> str:
    return f"at://{did}/{POST_COLLECTION}/{rkey}"


def _parse_time(value: Optional[str], fallback_us: int) -> datetime:
    if value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            pass
    return datetime.fromtimestamp(fallback_us / 1_000_000, tz=timezone.utc)


class LRU(OrderedDict):
    def __init__(self, maxsize: int):
        super().__init__()
        self.maxsize = maxsize

    def put(self, k, v):
        self[k] = v
        self.move_to_end(k)
        if len(self) > self.maxsize:
            self.popitem(last=False)


class CapturedIndex:
    """URIs we stored, with when we stored them, so a later deletion can be forwarded.
    Kept for the retention period (30 days); persisted by the worker."""

    def __init__(self, retention_s: int = 30 * 86400):
        self.retention_s = retention_s
        self.items: dict[str, float] = {}

    def add(self, uri: str, now: Optional[float] = None) -> None:
        self.items[uri] = now or time.time()

    def pop(self, uri: str) -> bool:
        return self.items.pop(uri, None) is not None

    def prune(self, now: Optional[float] = None) -> None:
        cut = (now or time.time()) - self.retention_s
        self.items = {u: t for u, t in self.items.items() if t >= cut}


@dataclass
class FilterState:
    recent_posts: LRU = field(default_factory=lambda: LRU(500_000))         # uri -> created_at (epoch ms)
    pair_times: LRU = field(default_factory=lambda: LRU(200_000))           # (a, b) -> deque of epoch s
    captured: CapturedIndex = field(default_factory=CapturedIndex)


def signals_for(text: str, latency_ms: Optional[int], rapid_pair: bool) -> list[str]:
    s = []
    if latency_ms is not None and latency_ms < FAST_REPLY_MS:
        s.append("fast_reply")
    if rapid_pair:
        s.append("rapid_pair_exchange")
    if AGENT_URL.search(text):
        s.append("agent_protocol_url")
    if EVM_ADDR.search(text) or SOL_ADDR.search(text):
        s.append("wallet_address")
    if SELF_DECLARED.search(text):
        s.append("self_declared_ai")
    if PROMPT_ARTIFACT.search(text) or JSON_LIKE.match(text):
        s.append("prompt_artifact")
    return s


def process_message(msg: dict, state: FilterState, sanitizer: Sanitizer) -> list[UnifiedEvent]:
    """Turn one Jetstream message into zero, one or two UnifiedEvents (a deletion may come first)."""
    if msg.get("kind") != "commit":
        return []
    commit = msg.get("commit") or {}
    if commit.get("collection") != POST_COLLECTION:
        return []
    did, rkey, op = msg.get("did"), commit.get("rkey"), commit.get("operation")
    if not did or not rkey:
        return []
    uri = post_uri(did, rkey)
    time_us = int(msg.get("time_us") or 0)
    out: list[UnifiedEvent] = []

    if op in ("delete", "update") and state.captured.pop(uri):
        out.append(UnifiedEvent(event_id=stable_id(uri, "delete", str(time_us)), channel=Channel.BLUESKY, event_type=EventType.DELETION, actor_id=did,
                                timestamp=datetime.fromtimestamp(time_us / 1e6, tz=timezone.utc) if time_us else datetime.now(timezone.utc),
                                source_ref=uri, metadata_json={"reason": op}))
    if op == "delete":
        return out
    if op not in ("create", "update"):
        return out

    record = commit.get("record") or {}
    text = str(record.get("text") or "")
    created = _parse_time(record.get("createdAt"), time_us or int(time.time() * 1e6))
    created_ms = int(created.timestamp() * 1000)
    # Reply latency uses the relay's receive time (time_us), not "createdAt": createdAt is written by the
    # posting client and can be copied or faked, which produced a median "reply time" of 1 ms (6 Dec 2026).
    seen_ms = time_us // 1000 if time_us else created_ms
    state.recent_posts.put(uri, seen_ms)

    reply = record.get("reply") or {}
    parent_uri = (reply.get("parent") or {}).get("uri")
    root_uri = (reply.get("root") or {}).get("uri")
    target = did_from_uri(parent_uri)
    latency_ms = None
    rapid = False
    if parent_uri:
        parent_ms = state.recent_posts.get(parent_uri)
        if parent_ms is not None and seen_ms >= parent_ms:
            latency_ms = seen_ms - parent_ms
        if target and target != did:
            key = (did, target)
            now_s = seen_ms / 1000
            times = state.pair_times.get(key) or deque(maxlen=20)
            times.append(now_s)
            state.pair_times.put(key, times)
            back = state.pair_times.get((target, did)) or ()
            recent = [t for t in list(times) + list(back) if now_s - t <= RAPID_PAIR_WINDOW_S]
            rapid = len(recent) >= RAPID_PAIR_COUNT and len(back) > 0

    sig = signals_for(text, latency_ms, rapid)
    if not sig:
        return out

    clean = sanitizer.sanitize(text)
    facets = record.get("facets") or []
    out.append(UnifiedEvent(
        event_id=stable_id(uri, str(commit.get("cid") or commit.get("rev") or "")),
        channel=Channel.BLUESKY,
        event_type=EventType.REPLY if parent_uri else EventType.POST,
        actor_id=did,
        target_id=target,
        timestamp=created,
        latency_ms=latency_ms,
        payload_sanitized=clean.text,
        redactions=clean.redactions,
        source_ref=uri,
        metadata_json={
            "signals": sig,
            "root_did": did_from_uri(root_uri),
            "langs": (record.get("langs") or [])[:3],
            "link_facets": sum(1 for f in facets for feat in (f.get("features") or []) if str(feat.get("$type", "")).endswith("#link")),
            "text_len": len(text),
        },
    ))
    state.captured.add(uri)
    return out
