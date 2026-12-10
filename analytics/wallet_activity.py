"""Internal wallet activity answers for TechniHub's agent sensor (never published).

TechniHub's sensor sees payment wallets of AI agents that visit websites. To join a wallet's payment
activity seen here on Base, the sensor writes the observatory pseudonyms it needs (one "w_" code per
line) to `wanted_wallets.txt` in a private share directory on the same server; this job answers with
daily counts for exactly those pseudonyms in `wallet_activity.json`. Nothing else is exported, no raw
address exists here, and the file is not public. Runs inside the hourly analytics job.

Answer format: {"generated": "...", "wallets": {"w_...": {"YYYY-MM-DD": {"payments": n, "x402": n,
"counterparties": n, "usdc": amount}}}}; automated_wallets.json also has "payees": {"w_...": {"w_recipient": usdc}}.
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
        q = ("SELECT actor_id, substr(CAST(\"timestamp\" AS VARCHAR), 1, 10) AS d, count(*), "
            "sum(CASE WHEN CAST(metadata_json AS VARCHAR) LIKE '%x402_style_payment%' THEN 1 ELSE 0 END), "
            "count(DISTINCT target_id), sum(coalesce(" + _usdc(con) + ", 0)) FROM events "
            f"WHERE channel = 'onchain_base' AND actor_id IN ({marks}) GROUP BY actor_id, d")
        try:
            rows = con.execute(q, part).fetchall()
        except Exception:                       # amounts are an extra: never lose the counts over them
            rows = [r + (0,) for r in con.execute(q.replace(", sum(coalesce(" + _usdc(con) + ", 0))", ""), part).fetchall()]
        for actor, day, n, x402, cps, units in rows:
            out.setdefault(actor, {})[str(day)] = {"payments": int(n), "x402": int(x402 or 0), "counterparties": int(cps),
                                                   "usdc": round(float(units or 0) / 1e6, 6)}
    return out


def _usdc(con) -> str:
    """USDC units from the event metadata, for DuckDB (the observatory) or SQLite (tests)."""
    import sqlite3
    if isinstance(con, sqlite3.Connection):
        return "CAST(json_extract(metadata_json, '$.usdc_units') AS REAL)"
    return "TRY_CAST(json_extract_string(CAST(metadata_json AS VARCHAR), '$.usdc_units') AS DOUBLE)"
MAX_PAYEES = 20


def _safe_payees(con, wanted):
    try:
        return payees(con, wanted)
    except Exception:
        return {}


def payees(con, wanted: list[str]) -> dict:
    """USDC each wallet paid to each recipient code (top MAX_PAYEES per wallet), over the data kept here."""
    out: dict[str, dict] = {}
    for i in range(0, len(wanted), CHUNK):
        part = wanted[i:i + CHUNK]
        marks = ",".join("?" * len(part))
        rows = con.execute(
            f"SELECT actor_id, target_id, sum(coalesce({_usdc(con)}, 0)) AS u FROM events WHERE channel = 'onchain_base' "
            f"AND actor_id IN ({marks}) AND target_id IS NOT NULL GROUP BY actor_id, target_id "
            "QUALIFY row_number() OVER (PARTITION BY actor_id ORDER BY u DESC) <= " + str(MAX_PAYEES), part).fetchall()
        for actor, target, units in rows:
            if units:
                out.setdefault(actor, {})[target] = round(float(units) / 1e6, 6)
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


def automated_wallets(con, days: int = 1, min_score: float = 0.6) -> dict:
    """Wallet codes on Base flagged as likely automated in the last `days` days, with daily counts per code.
    Codes are the observatory's own pseudonyms ("w_"); no address exists here."""
    flagged = con.execute(
        "SELECT DISTINCT unnest(actor_ids) AS a FROM behavioral_alerts "
        f"WHERE score >= ? AND created_at >= now() - INTERVAL {int(days)} DAY", [min_score]).fetchall()
    codes = sorted({a for (a,) in flagged if isinstance(a, str) and CODE_RE.match(a)})[:MAX_WANTED]
    return activity(con, codes) if codes else {}


def export_automated_wallets(con, share: Path | None = None) -> int:
    """Internal answer for TechniHub's sensor (never published): automated Base wallets and their daily counts,
    written to the same private share as wallet_activity.json."""
    share = share or Path(os.environ.get("OBSERVATORY_SHARE_DIR", ""))
    if not str(share) or not share.is_dir():
        return 0
    w = automated_wallets(con)
    doc = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "wallets": w,
           "payees": _safe_payees(con, sorted(w)) if w else {}}
    tmp = share / "automated_wallets.json.tmp"
    tmp.write_text(json.dumps(doc, separators=(",", ":")))
    os.replace(tmp, share / "automated_wallets.json")
    return len(doc["wallets"])
