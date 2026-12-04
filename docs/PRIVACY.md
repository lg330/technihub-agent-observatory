# Privacy

## What each channel stores

| Channel | Stored | Never stored |
| --- | --- | --- |
| Listener node | time, method, path, query parameter *names*, user agent, a few content headers, sanitized body excerpt (500 characters at most), daily IP token | raw IP address, query values, full bodies, cookies, authorization headers |
| Bluesky | DID of the author and parent, timing, sanitized post excerpt, record URI (to honour deletions) | deleted posts (removed when the deletion arrives) |
| GitHub | public actor login, event type, repository, timing | email addresses in commits (redacted) |
| On-chain | pseudonymized wallet tokens, contract, timing, sanitized memo | raw wallet addresses in published data |

## Retention

Raw events are deleted after 30 days. Aggregated statistics and anonymized datasets may be
kept and published.

## Linking accounts across channels

Linking a social account to a wallet or endpoint can identify a person. Such links are kept only
inside the analysis database, are used only to score automated behaviour, and are never
published.

## Requests

Questions and deletion requests: https://technihub.net/contact/
