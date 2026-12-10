from observatory.core.sanitizer import Pseudonymizer, Sanitizer
from collectors.onchain.rules import (SEL_TRANSFER, SEL_TRANSFER_WITH_AUTH, USDC_BASE, ChainState,
                                      analyze_block, decode_memo, erc20_amount)
from collectors.onchain.worker import next_range

P = Pseudonymizer(master_salt="m-0123456789abcdef", research_salt="r-0123456789abcdef")
S = Sanitizer(P, use_ner=False)
ALICE = "0x1111111111111111111111111111111111111111"
BOB = "0x2222222222222222222222222222222222222222"
REG = "0x3333333333333333333333333333333333333333"


def word(x) -> str:
    return (x[2:] if isinstance(x, str) else hex(x)[2:]).rjust(64, "0")


def tx(frm=ALICE, to=BOB, value=0, data="0x", h="0xaa", nonce=1):
    return {"hash": h, "from": frm, "to": to, "value": hex(value), "input": data, "nonce": hex(nonce)}


def block(txs, n=100, ts=1_796_000_000):
    return {"number": hex(n), "timestamp": hex(ts), "transactions": txs}


def run(txs, watch=()):
    return analyze_block(block(txs), ChainState(watchlist=set(watch)), P, S)


def test_plain_large_transfer_ignored():
    assert run([tx(value=10 ** 18)]) == []


def test_micro_native_transfer_pseudonymized():
    out = run([tx(value=10 ** 12)])
    e = out[0]
    assert "micro_transfer" in e.metadata_json["signals"] and e.event_type == "micro_transfer"
    assert ALICE not in e.to_json() and e.actor_id.startswith("w_") and e.target_id.startswith("w_")


def test_usdc_micro_and_x402_style():
    data = "0x" + SEL_TRANSFER_WITH_AUTH + word(ALICE) + word(BOB) + word(250_000) + word(0) + word(2**40) + word(7)
    out = run([tx(frm="0x9999999999999999999999999999999999999999", to=USDC_BASE, data=data)])
    sig = out[0].metadata_json["signals"]
    assert "x402_style_payment" in sig and "micro_transfer" in sig and out[0].metadata_json["usdc_units"] == 250_000
    assert out[0].target_id == P.wallet(BOB)
    assert out[0].actor_id == P.wallet(ALICE)                    # the payer, not the relayer that sent it
    assert out[0].metadata_json["relayer"] == P.wallet("0x9999999999999999999999999999999999999999")


def test_erc20_decode():
    data = "0x" + SEL_TRANSFER + word(BOB) + word(5)
    assert erc20_amount(data) == (SEL_TRANSFER, BOB, 5)


def test_watchlist_contract_kept_raw():
    out = run([tx(to=REG, data="0x12345678" + "00" * 32)], watch=[REG])
    assert out[0].target_id == REG and "watchlist_contract" in out[0].metadata_json["signals"]


def test_calldata_memo_sanitized():
    memo = "agent task done; contact ops@example.com"
    out = run([tx(value=10 ** 18, data="0x" + memo.encode().hex())])
    e = out[0]
    assert "calldata_memo" in e.metadata_json["signals"] and "ops@example.com" not in e.payload_sanitized
    assert decode_memo("0x" + "ff" * 40) is None


def test_high_frequency_pair():
    st = ChainState()
    hits = []
    for i in range(6):
        hits += analyze_block(block([tx(value=10 ** 16, h=f"0x{i:02x}")], ts=1_796_000_000 + i * 30), st, P, S)
    assert any("high_frequency_pair" in e.metadata_json["signals"] for e in hits)


def test_stable_ids_and_backfill_cap():
    a, b = run([tx(value=10 ** 12, h="0xabc")]), run([tx(value=10 ** 12, h="0xabc")])
    assert a[0].event_id == b[0].event_id
    assert list(next_range(None, 50)) == [50]
    assert list(next_range(48, 50)) == [49, 50]
    assert len(next_range(0, 10_000)) == 300
