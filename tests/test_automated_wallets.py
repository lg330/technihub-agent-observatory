"""Internal automated-wallet answer (analytics/wallet_activity.py): synthetic events only."""
import json
from pathlib import Path

import pytest

duckdb = pytest.importorskip("duckdb")

from analytics.wallet_activity import automated_wallets, export_automated_wallets

SCHEMA = Path(__file__).resolve().parent.parent / "observatory" / "core" / "schema.sql"


def _db():
    con = duckdb.connect(":memory:")
    con.execute(SCHEMA.read_text())
    return con


def _event(con, i, actor, target, meta="{}"):
    con.execute("INSERT INTO events (event_id, schema_version, channel, event_type, actor_id, target_id, \"timestamp\", "
                "observed_at, latency_ms, payload_sanitized, redactions, source_ref, metadata_json) VALUES "
                "(?, '1', 'onchain_base', 'transfer', ?, ?, now(), now(), NULL, '', 0, NULL, ?)", [f"e{i}", actor, target, meta])


def test_only_flagged_wallet_codes_are_exported(tmp_path):
    con = _db()
    bot, person = "w_" + "a" * 16, "w_" + "b" * 16
    for i in range(5):
        _event(con, i, bot, f"t{i}", '{"x402_style_payment": true}' if i < 2 else "{}")
    _event(con, 9, person, "t9")
    con.execute("INSERT INTO behavioral_alerts VALUES ('a1','timing','24h',?,0.9,'likely automated','{}',now())", [[bot, "ip_x"]])
    con.execute("INSERT INTO behavioral_alerts VALUES ('a2','timing','24h',?,0.3,'likely automated','{}',now())", [[person]])
    out = automated_wallets(con)
    assert list(out) == [bot]
    day = next(iter(out[bot].values()))
    assert day["payments"] == 5 and day["x402"] == 2 and day["counterparties"] == 5
    assert export_automated_wallets(con, tmp_path) == 1
    doc = json.loads((tmp_path / "automated_wallets.json").read_text())
    assert bot in doc["wallets"] and person not in doc["wallets"]


def test_usdc_totals_and_payees(tmp_path):
    con = _db()
    bot = "w_" + "c" * 16
    for i in range(3):
        _event(con, i, bot, "w_" + "d" * 16, '{"usdc_units": 250000, "x402_style_payment": true}')
    _event(con, 7, bot, "w_" + "e" * 16, '{"usdc_units": 1000000}')
    con.execute("INSERT INTO behavioral_alerts VALUES ('a3','timing','24h',?,0.9,'likely automated','{}',now())", [[bot]])
    day = next(iter(automated_wallets(con)[bot].values()))
    assert day["usdc"] == 1.75
    export_automated_wallets(con, tmp_path)
    doc = json.loads((tmp_path / "automated_wallets.json").read_text())
    assert doc["payees"][bot] == {"w_" + "e" * 16: 1.0, "w_" + "d" * 16: 0.75}
