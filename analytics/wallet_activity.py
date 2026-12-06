"""Internal wallet activity answers for TechniHub's agent sensor (never published).

TechniHub's sensor sees payment wallets of AI agents that visit websites. To join a wallet's payment
activity seen here on Base, the sensor writes the observatory pseudonyms it needs (one "w_" code per
line) to `wanted_wallets.txt` in a private share directory on the same server; this job answers with
daily counts for exactly those pseudonyms in `wallet_activity.json`. Nothing else is exported, no raw
address exists here, and the file is not public. Runs inside the hourly analytics job.

Answer format: {"generated": "...", "wallets": {"w_...": {"YYYY-MM-DD": {"payments": n, "x402": n,
"counterparties": n}}}}
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

CODE_RE = re.compile(r"^w_[0-9a-f]{16}$")
MAX_WANTED = 10_000
CHUNK = 500


def read_wanted(share: Path) -> list[str]:
    try:
        lines = (share / "wanted_wallets.txt").read_text().splitlines()
    except OSError:
        return []
    out = sorted({x.strip() for x in lines if CODE_RE.match(x.strip())})
    return out[:MAX_WANTED]


def activity(con, wanted: list[str]) -> dict:
    out: dict[str, dict] = {}
    for i in range(0, len(wanted), CHUNK):
        part = wanted[i:i + CHUNK]
        marks = ",".join("?" * len(part))
        rows = con.execute(
            "SELECT actor_id, substr(CAST(\"timestamp\" AS VARCHAR), 1, 10) AS d, count(*), "
            "sum(CASE WHEN CAST(metadata_json AS VARCHAR) LIKE '%x402_style_payment%' THEN 1 ELSE 0 END), "
            "count(DISTINCT target_id) FROM events "
            f"WHERE channel = 'onchain_base' AND actor_id IN ({marks}) GROUP BY actor_id, d", part).fetchall()
        for actor, day, n, x402, cps in rows:
            out.setdefault(actor, {})[str(day)] = {"payments": int(n), "x402": int(x402 or 0), "counterparties": int(cps)}
    return out


def export_wallet_activity(con, share: Path | None = None) -> int:
    share = share or Path(os.environ.get("OBSERVATORY_SHARE_DIR", ""))
    if not str(share) or not share.is_dir():
        return 0
    wanted = read_wanted(share)
    doc = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "wallets": activity(con, wanted) if wanted else {}}
    tmp = share / "wallet_activity.json.tmp"
    tmp.write_text(json.dumps(doc, separators=(",", ":")))
    os.replace(tmp, share / "wallet_activity.json")
    return len(doc["wallets"])
