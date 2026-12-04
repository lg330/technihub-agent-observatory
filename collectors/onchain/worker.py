"""On-chain indexer: polls an EVM JSON-RPC endpoint (Base by default) block by block.

Polling over HTTP needs no API key (public endpoint) and is enough for Base's 2-second blocks.
A provider URL can be set in RPC_URL for higher limits. The last processed block is
checkpointed; on restart the gap is back-filled (capped, so a long outage cannot flood the queue).

Run: python -m collectors.onchain.worker
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.request
from pathlib import Path

from observatory.core.sanitizer import Pseudonymizer, Sanitizer
from observatory.core.sinks import sink_from_env

from .rules import ChainState, analyze_block

RPC_URL = os.environ.get("RPC_URL", "https://mainnet.base.org")
STATE_DIR = Path(os.environ.get("OBSERVATORY_STATE_DIR", "data/state"))
CHECKPOINT = STATE_DIR / "onchain_last_block.txt"
WATCHLIST_FILE = Path(os.environ.get("ONCHAIN_WATCHLIST", "collectors/onchain/watchlist.txt"))
MAX_BACKFILL = int(os.environ.get("ONCHAIN_MAX_BACKFILL", "300"))
POLL_S = float(os.environ.get("ONCHAIN_POLL_SECONDS", "2"))

log = logging.getLogger("observatory.onchain")


class RPC:
    def __init__(self, url: str, timeout: float = 15):
        self.url, self.timeout, self._id = url, timeout, 0

    def call(self, method: str, params: list):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}).encode()
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json", "User-Agent": "technihub-agent-observatory/0.1"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            msg = json.loads(resp.read())
        if "error" in msg:
            raise RuntimeError(msg["error"])
        return msg["result"]

    def head(self) -> int:
        return int(self.call("eth_blockNumber", []), 16)

    def block(self, n: int) -> dict:
        return self.call("eth_getBlockByNumber", [hex(n), True])


def load_watchlist(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {ln.split("#")[0].strip().lower() for ln in path.read_text().splitlines() if ln.split("#")[0].strip()}


def next_range(last: int | None, head: int) -> range:
    if last is None:
        return range(head, head + 1)
    start = max(last + 1, head - MAX_BACKFILL + 1)
    return range(start, head + 1)


def run(rpc: RPC | None = None, max_loops: int | None = None) -> None:
    rpc = rpc or RPC(RPC_URL)
    sink = sink_from_env()
    pseudo = Pseudonymizer()
    sanitizer = Sanitizer(pseudo)
    state = ChainState(watchlist=load_watchlist(WATCHLIST_FILE))
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    last = int(CHECKPOINT.read_text()) if CHECKPOINT.exists() else None
    loops, backoff = 0, 1.0
    while max_loops is None or loops < max_loops:
        loops += 1
        try:
            head = rpc.head()
            for n in next_range(last, head):
                for event in analyze_block(rpc.block(n), state, pseudo, sanitizer):
                    sink.write(event)
                last = n
                CHECKPOINT.write_text(str(last))
            backoff = 1.0
            time.sleep(POLL_S)
        except Exception as exc:
            log.warning("rpc error: %s; retrying in %.0fs", exc, backoff)
            time.sleep(backoff)
            backoff = min(60.0, backoff * 2)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run()


if __name__ == "__main__":
    main()
