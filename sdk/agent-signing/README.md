# raidar-sign

Sign your AI agent's HTTP requests with **Web Bot Auth** (HTTP Message Signatures, RFC 9421), so websites can verify
which operator runs the agent instead of trusting a user-agent string that anyone can copy.

- `python/raidar_sign.py` (needs `cryptography`)
- `js/raidar-sign.mjs` (Node 18+, no dependencies)

## Three steps

1. Generate a key once and keep the private key secret.
2. Publish the key directory (`directoryJson()` / `directory_json()`) at
   `https://<your-domain>/.well-known/http-message-signatures-directory`
   with content type `application/http-message-signatures-directory+json`.
3. Add the three headers from `headers(url, directoryUrl)` to every request your agent sends.

## Check it

Point your agent at the free Agent check: <https://observatory.technihub.net/agent-check>. It reports whether the
signature verifies and gives your agent a stable rAIdar ID. Optionally your agent can also prove its payment wallet
there.

Apache-2.0. From TechniHub FZE (rAIdar).

## Use it in CI

`python/agent_check.py` runs the Agent check with your key and exits non-zero if the signature does not verify, so a
broken key or directory fails your build. Store the private key as a CI secret (`RAIDAR_KEY_B64`) and set
`RAIDAR_DIRECTORY` to your directory URL. Once verified, your agent's page and badge are available from the check's
report (Recognised by rAIdar is opt-in).
