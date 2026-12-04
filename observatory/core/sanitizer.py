"""Pre-storage sanitization: nothing is written to disk or published before it passes through here.

Two jobs:
1. ``sanitize(text)`` removes personal data and secrets from free text (posts, calldata memos,
   request bodies) and reports how many items it removed and of which kind.
2. ``Pseudonymizer`` turns identifiers that could point to a person (IP addresses, wallet
   addresses) into salted, non-reversible tokens. IP tokens rotate daily, so a visitor cannot be
   followed across days; wallet tokens use a stable research salt so behaviour can be analysed
   over time without publishing the address.

Regex rules run first and always. Named-entity recognition (Microsoft Presidio) is an optional
second pass for names and places; it runs only when the package is installed and enabled.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Callable, Optional

REDACTED = "[REDACTED:{kind}]"


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _iban_ok(raw: str) -> bool:
    s = raw.replace(" ", "").upper()
    if not 15 <= len(s) <= 34:
        return False
    s = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in s)
    return int(num) % 97 == 1


def _valid_ip(raw: str) -> bool:
    try:
        ipaddress.ip_address(raw)
        return True
    except ValueError:
        return False


@dataclass(frozen=True)
class Rule:
    kind: str
    pattern: re.Pattern
    check: Optional[Callable[[str], bool]] = None  # extra validation on the matched text
    group: int = 0                                  # which group to redact (0 = whole match)


def _r(p: str, flags: int = 0) -> re.Pattern:
    return re.compile(p, flags)


# Order matters: long, specific secrets first so a generic rule never half-redacts them.
RULES: list[Rule] = [
    Rule("PRIVATE_KEY_BLOCK", _r(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    Rule("JWT", _r(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    Rule("ANTHROPIC_KEY", _r(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    Rule("OPENAI_KEY", _r(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}")),
    Rule("AWS_ACCESS_KEY", _r(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    Rule("GITHUB_TOKEN", _r(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    Rule("SLACK_TOKEN", _r(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    Rule("GOOGLE_API_KEY", _r(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    Rule("STRIPE_KEY", _r(r"\b(?:sk|rk|pk)_(?:live|test)_[0-9A-Za-z]{16,}\b")),
    Rule("BEARER_TOKEN", _r(r"(?i)\bbearer\s+([A-Za-z0-9._~+/-]{16,}=*)"), group=1),
    Rule("SECRET_ASSIGNMENT", _r(r"(?i)\b(?:api[_-]?key|secret(?:[_-]?key)?|password|passwd|pwd|access[_-]?token|auth[_-]?token|client[_-]?secret)\b[\"']?\s*[:=]\s*[\"']?([^\s\"',;]{6,})"), group=1),
    Rule("SEED_PHRASE", _r(r"(?i)\b(?:seed phrase|mnemonic|recovery phrase)\b\W{0,5}((?:[a-z]{3,8}\s+){11,23}[a-z]{3,8})"), group=1),
    Rule("CRYPTO_PRIVATE_KEY", _r(r"(?i)(?:priv(?:ate)?[\s_-]*key|secret)\W{0,12}((?:0x)?[a-f0-9]{64})\b"), group=1),
    Rule("HEX_SECRET_64", _r(r"(?<![0-9a-fA-Fx])[a-fA-F0-9]{64}(?![0-9a-fA-F])")),  # bare 64-hex; tx hashes carry 0x and are left alone
    Rule("EMAIL", _r(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    Rule("EMIRATES_ID", _r(r"\b784-?\d{4}-?\d{7}-?\d\b")),
    Rule("IBAN", _r(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b"), check=_iban_ok),
    Rule("CARD_NUMBER", _r(r"\b(?:\d[ -]?){13,19}\b"), check=lambda m: _luhn_ok(re.sub(r"\D", "", m)) and 13 <= len(re.sub(r"\D", "", m)) <= 19),
    Rule("PHONE", _r(r"(?<![\w+])(?:\+|00)\d{1,3}[\s.-]?(?:\(?\d{1,4}\)?[\s.-]?){2,5}\d{2,4}\b|\b0[5-9]\d[\s.-]?\d{3}[\s.-]?\d{4}\b")),
    Rule("IP_ADDRESS", _r(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|(?<![\w:])(?:[A-Fa-f0-9]{0,4}:){2,7}[A-Fa-f0-9]{0,4}(?![\w:])"), check=_valid_ip),
]

EVM_ADDRESS = re.compile(r"\b0x[a-fA-F0-9]{40}\b")


@dataclass
class SanitizeResult:
    text: str
    redactions: int = 0
    kinds: Counter = field(default_factory=Counter)


class Pseudonymizer:
    """Salted, non-reversible identifiers. Salts come from the environment, never from code."""

    def __init__(self, master_salt: Optional[str] = None, research_salt: Optional[str] = None):
        master = master_salt or os.environ.get("OBSERVATORY_IP_SALT")
        research = research_salt or os.environ.get("OBSERVATORY_RESEARCH_SALT")
        if not master or not research:
            raise RuntimeError("Set OBSERVATORY_IP_SALT and OBSERVATORY_RESEARCH_SALT (long random strings) before collecting data")
        self._master = master.encode()
        self._research = research.encode()

    @staticmethod
    def _tok(key: bytes, value: str, n: int = 16) -> str:
        return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()[:n]

    def ip(self, address: str, day: Optional[date] = None) -> str:
        """IP token rotates every UTC day: same visitor, same day, same token; next day, unlinkable."""
        day = day or datetime.now(timezone.utc).date()
        day_key = hmac.new(self._master, day.isoformat().encode(), hashlib.sha256).digest()
        return "ip_" + self._tok(day_key, address.strip().lower())

    def wallet(self, address: str) -> str:
        return "w_" + self._tok(self._research, address.strip().lower())


class Sanitizer:
    def __init__(self, pseudonymizer: Optional[Pseudonymizer] = None, use_ner: Optional[bool] = None):
        self.pseudo = pseudonymizer
        want_ner = use_ner if use_ner is not None else os.environ.get("OBSERVATORY_NER", "0") == "1"
        self._ner = None
        if want_ner:
            try:  # optional dependency
                from presidio_analyzer import AnalyzerEngine  # type: ignore
                from presidio_anonymizer import AnonymizerEngine  # type: ignore
                self._ner = (AnalyzerEngine(), AnonymizerEngine())
            except ImportError:
                self._ner = None

    @property
    def ner_active(self) -> bool:
        return self._ner is not None

    def sanitize(self, text: Optional[str]) -> SanitizeResult:
        if not text:
            return SanitizeResult(text="")
        out = str(text)
        kinds: Counter = Counter()

        for rule in RULES:
            def repl(m: re.Match, rule: Rule = rule) -> str:
                target = m.group(rule.group)
                if target is None or (rule.check and not rule.check(target)):
                    return m.group(0)
                kinds[rule.kind] += 1
                if rule.group == 0:
                    return REDACTED.format(kind=rule.kind)
                start, end = m.start(rule.group) - m.start(0), m.end(rule.group) - m.start(0)
                whole = m.group(0)
                return whole[:start] + REDACTED.format(kind=rule.kind) + whole[end:]
            out = rule.pattern.sub(repl, out)

        # Wallet addresses are public on-chain, but in free text they can tie a person to a wallet.
        # Keep the behaviour signal, drop the address: replace with a pseudonym (or a tag if no salt).
        def wallet_repl(m: re.Match) -> str:
            kinds["EVM_ADDRESS"] += 1
            return self.pseudo.wallet(m.group(0)) if self.pseudo else REDACTED.format(kind="EVM_ADDRESS")
        out = EVM_ADDRESS.sub(wallet_repl, out)

        if self._ner is not None:
            analyzer, anonymizer = self._ner
            findings = analyzer.analyze(text=out, language="en", entities=["PERSON", "LOCATION", "NRP"])
            if findings:
                for f in findings:
                    kinds["NER_" + f.entity_type] += 1
                out = anonymizer.anonymize(text=out, analyzer_results=findings).text

        return SanitizeResult(text=out, redactions=sum(kinds.values()), kinds=kinds)


_default: Optional[Sanitizer] = None


def sanitize(text: Optional[str]) -> SanitizeResult:
    """Module-level helper using a sanitizer without pseudonymizer (wallets become tags)."""
    global _default
    if _default is None:
        _default = Sanitizer()
    return _default.sanitize(text)
