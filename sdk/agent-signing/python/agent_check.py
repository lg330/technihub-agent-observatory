"""Run the free rAIdar Agent check for your signed agent (for example in CI) and print the result.

    RAIDAR_KEY_B64=<your private key> RAIDAR_DIRECTORY=https://<your-domain>/.well-known/http-message-signatures-directory \
    python agent_check.py

Exits 0 when the signature verifies, 1 otherwise. Apache-2.0.
"""
import json
import os
import sys
import time
import urllib.request

from raidar_sign import Signer

BASE = "https://observatory.technihub.net/agent-check"


def get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": os.environ.get("RAIDAR_UA", "AgentCheckCI/1.0"),
                                               "Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read() or b"{}")


def main():
    s = Signer.from_private_key_b64(os.environ["RAIDAR_KEY_B64"])
    directory = os.environ["RAIDAR_DIRECTORY"]
    start = get(BASE + "/start")
    for url in start["steps"]:
        get(url, s.headers(url, directory))
        time.sleep(1)
    rep = {}
    for _ in range(24):
        time.sleep(5)
        rep = get(start["report"])
        if rep.get("status") != "pending":
            break
    print(json.dumps({k: rep.get(k) for k in ("signature", "signer", "technihub_agent_id", "identity_consistent")}, indent=1))
    return 0 if rep.get("signature") == "verified" else 1


if __name__ == "__main__":
    sys.exit(main())
