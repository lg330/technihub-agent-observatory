"""Unified Event Schema shared by every collector, the processor and the analytics engine.

One event = one observed interaction between an actor and a target on one channel.
Raw personal data never reaches this object: collectors pass payloads through
``observatory.core.sanitizer`` first, and identifiers that could point to a person
(IP addresses, wallets) are stored as salted pseudonyms.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "1.0"
MAX_PAYLOAD_CHARS = 4000  # stored text is a short, sanitized excerpt, never a full dump


class Channel(str, Enum):
    BLUESKY = "bluesky"
    GITHUB = "github"
    ONCHAIN_BASE = "onchain_base"
    LISTENER = "listener"


class EventType(str, Enum):
    # social / code
    POST = "post"
    REPLY = "reply"
    REPO_EVENT = "repo_event"
    # on-chain
    TX_CALL = "tx_call"
    MICRO_TRANSFER = "micro_transfer"
    # listener node
    DISCOVERY_PROBE = "discovery_probe"      # /.well-known/agent.json, /llms.txt, robots.txt ...
    MCP_HANDSHAKE = "mcp_handshake"          # JSON-RPC to /mcp
    A2A_HANDSHAKE = "a2a_handshake"          # requests to /a2a
    HTTP_REQUEST = "http_request"            # anything else that reached the node
    # deletions propagated from a source (e.g. a Bluesky post was deleted)
    DELETION = "deletion"


class UnifiedEvent(BaseModel):
    """Normalized interaction record. Immutable once created."""

    model_config = ConfigDict(frozen=True, use_enum_values=True)

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    schema_version: str = SCHEMA_VERSION
    channel: Channel
    event_type: EventType
    actor_id: str = Field(min_length=1, max_length=256, description="Source identity: DID, pseudonymized address or IP hash")
    target_id: Optional[str] = Field(default=None, max_length=256, description="Who or what the actor addressed, if anything")
    timestamp: datetime = Field(description="When the event happened at the source (UTC)")
    observed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    latency_ms: Optional[int] = Field(default=None, ge=0, description="Delay from the event it responds to, e.g. reply after parent")
    payload_sanitized: str = Field(default="", description="Redacted excerpt; output of the sanitizer only")
    redactions: int = Field(default=0, ge=0, description="How many items the sanitizer removed")
    source_ref: Optional[str] = Field(default=None, max_length=512, description="Stable source key (e.g. at:// URI, tx hash) used to honour deletions")
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @field_validator("timestamp", "observed_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v.astimezone(timezone.utc)

    @field_validator("payload_sanitized")
    @classmethod
    def _cap(cls, v: str) -> str:
        return v[:MAX_PAYLOAD_CHARS]

    @field_validator("metadata_json")
    @classmethod
    def _json_safe(cls, v: dict[str, Any]) -> dict[str, Any]:
        encoded = json.dumps(v, default=str)
        if len(encoded) > 8000:
            raise ValueError("metadata_json larger than 8000 characters")
        return json.loads(encoded)

    def to_json(self) -> str:
        return self.model_dump_json()


class BehavioralAlert(BaseModel):
    """Output of the analytics detectors (Step 5). Defined now so every stage agrees on it."""

    model_config = ConfigDict(frozen=True, use_enum_values=True)

    alert_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    detector: str
    window: str = Field(description="1h, 24h or 7d")
    actor_ids: list[str]
    score: float = Field(ge=0.0, le=1.0, description="Likelihood the behaviour is automated; never a verdict")
    label: str = Field(default="likely automated")
    evidence: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
