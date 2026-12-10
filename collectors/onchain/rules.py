"""Agent-signal rules for EVM blocks (pure functions, no network).

Input: a block as returned by eth_getBlockByNumber(<n>, true).
Output: UnifiedEvents for transactions that match at least one signal:
  - watchlist: call to a configured agent registry, escrow or payment contract
  - x402_style_payment: USDC transferWithAuthorization (EIP-3009), the pattern used by HTTP 402 agent payments
  - micro_transfer: tiny native or USDC transfer
  - high_frequency_pair: the same sender and receiver transacting repeatedly in a short window
  - calldata_memo: human-readable text carried in the transaction input
Addresses of people are never stored raw: every address except configured contracts becomes a
salted pseudonym (same salt as the sanitizer, so the same wallet matches across channels).
"""
from __future__ import annotations

import string
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from observatory.core.sanitizer import Pseudonymizer, Sanitizer
from observatory.core.schema import Channel, EventType, UnifiedEvent

USDC_BASE = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"  # Circle, developers.circle.com/stablecoins/usdc-contract-addresses (checked 4 Dec 2026)
SEL_TRANSFER = "a9059cbb"
SEL_TRANSFER_FROM = "23b872dd"
SEL_TRANSFER_WITH_AUTH = "e3ee160e"     # EIP-3009 transferWithAuthorization
SEL_RECEIVE_WITH_AUTH = "ef55bec6"      # EIP-3009 receiveWithAuthorization

MICRO_NATIVE_WEI = 10 ** 14             # 0.0001 ETH
MICRO_USDC_UNITS = 1_000_000            # 1 USDC (6 decimals)
PAIR_WINDOW_S = 600
PAIR_THRESHOLD = 5
MIN_MEMO_CHARS = 8
ID_NS = uuid.UUID("0b8d4f7e-1a62-4c0e-9d77-3c2a5b6e8f91")
PRINTABLE = set(string.printable)


def _int(h: Optional[str]) -> int:
    try:
        return int(h, 16) if h else 0
    except (TypeError, ValueError):
        return 0


def decode_memo(data_hex: str) -> Optional[str]:
    """Return readable text from calldata, if any: whole input, or bytes after a 4-byte selector."""
    if not data_hex or len(data_hex) < 2 * MIN_MEMO_CHARS + 2:
        return None
    raw = data_hex[2:] if data_hex.startswith("0x") else data_hex
    for start in (0, 8):
        try:
            text = bytes.fromhex(raw[start:]).decode("utf-8").strip("\x00").strip()
        except (ValueError, UnicodeDecodeError):
            continue
        if len(text) >= MIN_MEMO_CHARS and all(c in PRINTABLE or ord(c) > 127 for c in text) \
                and sum(c.isalpha() for c in text) >= len(text) * 0.4:
            return text
    return None


def erc20_amount(data_hex: str) -> tuple[Optional[str], Optional[str], int]:
    """(selector, recipient, amount) for transfer / transferFrom / transferWithAuthorization."""
    raw = (data_hex or "")[2:] if (data_hex or "").startswith("0x") else (data_hex or "")
    sel = raw[:8]
    args = [raw[8 + i * 64: 8 + (i + 1) * 64] for i in range(6)]
    if sel == SEL_TRANSFER and len(raw) >= 8 + 128:
        return sel, "0x" + args[0][-40:], _int(args[1])
    if sel in (SEL_TRANSFER_FROM, SEL_TRANSFER_WITH_AUTH, SEL_RECEIVE_WITH_AUTH) and len(raw) >= 8 + 192:
        return sel, "0x" + args[1][-40:], _int(args[2])
    return (sel or None), None, 0


def erc20_payer(data_hex: str) -> Optional[str]:
    """The paying address for transferFrom / transferWithAuthorization / receiveWithAuthorization (the first
    argument). For these, the transaction's sender is usually a relayer (an x402 facilitator), not the payer."""
    raw = (data_hex or "")[2:] if (data_hex or "").startswith("0x") else (data_hex or "")
    if raw[:8] in (SEL_TRANSFER_FROM, SEL_TRANSFER_WITH_AUTH, SEL_RECEIVE_WITH_AUTH) and len(raw) >= 8 + 192:
        return "0x" + raw[8:72][-40:]
    return None


class LRU(OrderedDict):
    def __init__(self, maxsize: int):
        super().__init__()
        self.maxsize = maxsize

    def get_or(self, k, default):
        if k in self:
            self.move_to_end(k)
            return self[k]
        self[k] = default
        if len(self) > self.maxsize:
            self.popitem(last=False)
        return default


@dataclass
class ChainState:
    watchlist: set[str] = field(default_factory=set)       # lower-case contract addresses
    pair_times: LRU = field(default_factory=lambda: LRU(200_000))
    network: str = "base"


def analyze_block(block: dict, state: ChainState, pseudo: Pseudonymizer, sanitizer: Sanitizer) -> list[UnifiedEvent]:
    ts = _int(block.get("timestamp")) or int(time.time())
    when = datetime.fromtimestamp(ts, tz=timezone.utc)
    events: list[UnifiedEvent] = []

    def name(addr: Optional[str]) -> Optional[str]:
        if not addr:
            return None
        a = addr.lower()
        if a in state.watchlist or a == USDC_BASE:
            return a                     # contracts are public infrastructure, not people
        return pseudo.wallet(a)

    for tx in block.get("transactions") or []:
        if not isinstance(tx, dict):
            continue
        frm, to = (tx.get("from") or "").lower(), (tx.get("to") or "").lower()
        data, value = tx.get("input") or "0x", _int(tx.get("value"))
        signals: list[str] = []
        meta: dict = {"block": _int(block.get("number")), "network": state.network}

        if to and to in state.watchlist:
            signals.append("watchlist_contract")
        sel, recipient, amount = erc20_amount(data) if to == USDC_BASE else (None, None, 0)
        payee = recipient or to
        payer = (erc20_payer(data) if to == USDC_BASE else None) or None
        if payer and payer != frm:
            meta["relayer"] = name(frm)        # the facilitator that submitted it; the payer is the actor
            frm = payer
        if sel in (SEL_TRANSFER_WITH_AUTH, SEL_RECEIVE_WITH_AUTH):
            signals.append("x402_style_payment")
        if (value and value < MICRO_NATIVE_WEI and data in ("0x", "")) or (sel and 0 < amount < MICRO_USDC_UNITS):
            signals.append("micro_transfer")
        if sel:
            meta["usdc_units"] = amount
        elif value:
            meta["native_wei"] = str(value)

        if frm and payee and frm != payee and (value or amount):
            times = state.pair_times.get_or((frm, payee), deque(maxlen=50))
            times.append(ts)
            if sum(1 for t in times if ts - t <= PAIR_WINDOW_S) >= PAIR_THRESHOLD:
                signals.append("high_frequency_pair")

        memo = decode_memo(data) if not sel else None
        clean = sanitizer.sanitize(memo) if memo else None
        if memo:
            signals.append("calldata_memo")

        if not signals:
            continue
        txh = (tx.get("hash") or "").lower()
        is_payment = any(s in signals for s in ("micro_transfer", "x402_style_payment", "high_frequency_pair"))
        events.append(UnifiedEvent(
            event_id=str(uuid.uuid5(ID_NS, txh or f"{meta['block']}:{frm}:{tx.get('nonce')}")),
            channel=Channel.ONCHAIN_BASE,
            event_type=EventType.MICRO_TRANSFER if is_payment else EventType.TX_CALL,
            actor_id=name(frm) or "unknown",
            target_id=name(payee),
            timestamp=when,
            payload_sanitized=clean.text if clean else "",
            redactions=clean.redactions if clean else 0,
            source_ref=txh or None,
            metadata_json={**meta, "signals": signals, "selector": sel or (data[2:10] if len(data) >= 10 else None)},
        ))
    return events
