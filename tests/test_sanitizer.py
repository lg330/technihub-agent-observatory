from datetime import date

import pytest

from observatory.core.sanitizer import Pseudonymizer, Sanitizer, sanitize

P = Pseudonymizer(master_salt="test-master-salt-0123456789", research_salt="test-research-salt-0123456789")
S = Sanitizer(P, use_ner=False)


@pytest.mark.parametrize("text,kind", [
    ("contact me at jane.doe@example.com please", "EMAIL"),
    ("key sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz012345", "ANTHROPIC_KEY"),
    ("OPENAI sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz01", "OPENAI_KEY"),
    ("aws AKIAIOSFODNN7EXAMPLE here", "AWS_ACCESS_KEY"),
    ("token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghij12", "GITHUB_TOKEN"),
    ("Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456", "BEARER_TOKEN"),
    ('{"api_key": "s3cr3tVALUE99"}', "SECRET_ASSIGNMENT"),
    ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U", "JWT"),
    ("card 4111 1111 1111 1111 ok", "CARD_NUMBER"),
    ("IBAN AE070331234567890123456", "IBAN"),
    ("ID 784-1990-1234567-1", "EMIRATES_ID"),
    ("call +971 50 123 4567 now", "PHONE"),
    ("from 203.0.113.42 again", "IP_ADDRESS"),
    ("v6 2001:db8::8a2e:370:7334 x", "IP_ADDRESS"),
    ("private key: 0x4c0883a69102937d6231471b5dbb6204fe5129617082792ae468d01a3f362318", "CRYPTO_PRIVATE_KEY"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJBAK\n-----END RSA PRIVATE KEY-----", "PRIVATE_KEY_BLOCK"),
])
def test_redacts(text, kind):
    r = S.sanitize(text)
    assert r.kinds[kind] >= 1, (text, r.text, r.kinds)
    assert f"[REDACTED:{kind}]" in r.text


def test_keeps_ordinary_text_and_tx_hashes():
    tx = "0x" + "ab" * 32
    text = f"Agent replied at 12:30:45 on block 1234567, tx {tx}, score 0.97"
    r = S.sanitize(text)
    assert r.text == text and r.redactions == 0


def test_invalid_card_and_ip_untouched():
    r = S.sanitize("order 4111 1111 1111 1112 and version 999.1.2.3")
    assert r.redactions == 0


def test_wallet_pseudonymized_consistently():
    w = "0x52908400098527886E0F7030069857D2E4169EE7"
    a = S.sanitize(f"pay {w}").text
    b = S.sanitize(f"again {w.lower()}").text
    assert w not in a and "w_" in a
    assert a.split()[-1] == b.split()[-1]


def test_wallet_tag_without_salt():
    assert "[REDACTED:EVM_ADDRESS]" in sanitize("0x52908400098527886E0F7030069857D2E4169EE7").text


def test_ip_tokens_rotate_daily():
    d1, d2 = date(2026, 12, 4), date(2026, 12, 5)
    assert P.ip("203.0.113.42", d1) == P.ip("203.0.113.42", d1)
    assert P.ip("203.0.113.42", d1) != P.ip("203.0.113.42", d2)
    assert "203" not in P.ip("203.0.113.42", d1)


def test_pseudonymizer_requires_salts(monkeypatch):
    monkeypatch.delenv("OBSERVATORY_IP_SALT", raising=False)
    monkeypatch.delenv("OBSERVATORY_RESEARCH_SALT", raising=False)
    with pytest.raises(RuntimeError):
        Pseudonymizer()


def test_empty_and_none():
    assert S.sanitize(None).text == "" and S.sanitize("").redactions == 0
