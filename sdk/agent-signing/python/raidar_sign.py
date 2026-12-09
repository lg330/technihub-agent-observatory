"""raidar_sign: sign your AI agent's HTTP requests with Web Bot Auth (HTTP Message Signatures, RFC 9421).

Websites and services that check Web Bot Auth (Cloudflare, rAIdar and others) can then verify which operator runs
the agent, instead of trusting a user-agent string anyone can copy.

    from raidar_sign import Signer
    s = Signer.generate()                      # once; keep s.private_key_b64() secret
    s.directory_json()                         # publish at https://<your-domain>/.well-known/http-message-signatures-directory
    headers = s.headers("https://example.com/page", "https://<your-domain>/.well-known/http-message-signatures-directory")
    requests.get("https://example.com/page", headers=headers)

Apache-2.0. Requires the `cryptography` package.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
import urllib.parse

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

__all__ = ["Signer"]
__version__ = "0.1.0"


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class Signer:
    def __init__(self, key: Ed25519PrivateKey):
        self.key = key
        raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.jwk = {"kty": "OKP", "crv": "Ed25519", "x": _b64u(raw)}
        members = json.dumps({"crv": "Ed25519", "kty": "OKP", "x": self.jwk["x"]}, separators=(",", ":"), sort_keys=True)
        self.keyid = _b64u(hashlib.sha256(members.encode()).digest())        # RFC 7638 JWK thumbprint

    @classmethod
    def generate(cls) -> "Signer":
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def from_private_key_b64(cls, b64: str) -> "Signer":
        return cls(Ed25519PrivateKey.from_private_bytes(base64.b64decode(b64)))

    def private_key_b64(self) -> str:
        from cryptography.hazmat.primitives.serialization import NoEncryption, PrivateFormat
        return base64.b64encode(self.key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode()

    def directory_json(self) -> str:
        """The key directory to publish (content type application/http-message-signatures-directory+json)."""
        return json.dumps({"keys": [self.jwk]})

    def headers(self, url: str, directory_url: str, ttl_s: int = 300, now: int | None = None) -> dict:
        """Signature-Agent, Signature-Input and Signature headers for one request to `url`."""
        now = int(time.time()) if now is None else now
        authority = urllib.parse.urlsplit(url).netloc.lower()
        agent = f'"{directory_url}"'
        params = (f'("@authority" "signature-agent";key="sig1");created={now};expires={now + ttl_s};'
                  f'keyid="{self.keyid}";alg="ed25519";nonce="{_b64u(os.urandom(16))}";tag="web-bot-auth"')
        base = f'"@authority": {authority}\n"signature-agent";key="sig1": {agent}\n"@signature-params": {params}'
        sig = base64.b64encode(self.key.sign(base.encode())).decode()
        return {"Signature-Agent": f"sig1={agent}", "Signature-Input": f"sig1={params}", "Signature": f"sig1=:{sig}:"}
