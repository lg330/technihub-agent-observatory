"""Internal wallet activity answers (synthetic pseudonyms only; sqlite stands in for DuckDB)."""
import json
import sqlite3

from analytics.wallet_activity import export_wallet_activity, read_wanted

A, B, C = "w_" + "a" * 16, "w_" + "b" * 16, "w_" + "c" * 16


def db():
    con = sqlite3.connect(":memory:")
    con.execute('CREATE TABLE events (channel TEXT, actor_id TEXT, target_id TEXT, "timestamp" TEXT, metadata_json TEXT)')
    rows = [("onchain_base", A, B, "2026-12-05 10:00:00+00", '{"signals": ["x402_style_payment"]}'),
            ("onchain_base", A, C, "2026-12-05 11:00:00+00", '{"signals": ["micro_transfer"]}'),
            ("onchain_base", A, B, "2026-12-06 09:00:00+00", '{"signals": ["x402_style_payment"]}'),
            ("onchain_base", C, A, "2026-12-06 09:00:00+00", '{"signals": ["micro_transfer"]}'),
            ("bluesky", A, None, "2026-12-06 09:00:00+00", "{}")]
    con.executemany("INSERT INTO events VALUES (?,?,?,?,?)", rows)
    return con


def test_only_requested_wallets_are_answered(tmp_path):
    (tmp_path / "wanted_wallets.txt").write_text(f"{A}\nnot-a-code\n0x{'1' * 40}\n{B}\n")
    assert read_wanted(tmp_path) == [A, B]
    assert export_wallet_activity(db(), tmp_path) == 1
    doc = json.loads((tmp_path / "wallet_activity.json").read_text())
    assert doc["wallets"] == {A: {"2026-12-05": {"payments": 2, "x402": 1, "counterparties": 2, "usdc": 0.0},
                                  "2026-12-06": {"payments": 1, "x402": 1, "counterparties": 1, "usdc": 0.0}}}


def test_no_request_no_answers_and_no_share_no_file(tmp_path):
    assert export_wallet_activity(db(), tmp_path) == 0
    assert json.loads((tmp_path / "wallet_activity.json").read_text())["wallets"] == {}
    assert export_wallet_activity(db(), tmp_path / "missing") == 0
