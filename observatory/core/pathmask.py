"""Masking of request paths and query strings, and the coarse routes that the public files use.

Used twice, on purpose (defence in depth):
1. by the listener, before a request is stored: ``mask_path`` and ``query_names``;
2. by the exporter (and scripts/remask_public_exports.py), before anything is published:
   ``public_route`` reduces a path to a small set of known routes, so the public daily files never
   carry a raw path, a query name or a query value.

Masking rules (applied to the percent-decoded text, so encoded values are caught too):
- email-like strings          -> {email}
- JWT-like a.b.c tokens, UUIDs, long opaque tokens (24+ chars) and long hex strings -> {token}
- runs of 6 or more digits, and phone-like digit groups (7+ digits with separators) -> {n}
"""
from __future__ import annotations

import re
from urllib.parse import quote, unquote, unquote_plus

MAX_PATH = 200
MAX_QUERY_NAME = 40
MAX_QUERY_NAMES = 20
BARE_QUERY = "{bare}"          # placeholder for a query part without "=" (its text is never kept)
OTHER = "{other}"

_EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)
_JWT = re.compile(r"[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}\b")
_LONG = re.compile(r"[A-Za-z0-9_+-]{24,}={0,2}")
_HEX = re.compile(r"(?<![A-Za-z0-9])[0-9a-fA-F]{16,}(?![A-Za-z0-9])")
_PHONE = re.compile(r"\+?\d[\d \t().-]{5,}\d")
_DIGITS = re.compile(r"\d{6,}")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


def _is_slug(run: str) -> bool:
    """Readable names such as 'oauth-authorization-server' are kept; opaque tokens are not."""
    parts = re.split(r"[-_]", run)
    return all(p.isalpha() and len(p) <= 20 for p in parts if p) and "+" not in run and "=" not in run


def _long(m: re.Match) -> str:
    return m.group(0) if _is_slug(m.group(0)) else "{token}"


def _hex(m: re.Match) -> str:
    s = m.group(0)
    return "{token}" if any(c.isdigit() for c in s) and any(c.isalpha() for c in s) else s


def _phone(m: re.Match) -> str:
    s = m.group(0)
    if _ISO_DATE.match(s.strip()) or sum(c.isdigit() for c in s) < 7:
        return s
    return "{n}"


def _decode(text: str) -> str:
    """Percent-decode until stable (catches double encoding); at most three rounds."""
    for _ in range(3):
        nxt = unquote(text)
        if nxt == text:
            break
        text = nxt
    return text


def mask_text(text: str) -> str:
    """Mask personal data and opaque identifiers in an already decoded string."""
    text = _EMAIL.sub("{email}", text)
    text = _JWT.sub("{token}", text)
    text = _UUID.sub("{token}", text)
    text = _LONG.sub(_long, text)
    text = _HEX.sub(_hex, text)
    text = _PHONE.sub(_phone, text)
    text = _DIGITS.sub("{n}", text)
    return text


def mask_path(path: str | None) -> str:
    """Masked, length-capped request path (no query). Segments without anything to mask keep their
    original spelling; a segment that needed masking is stored decoded, masked and re-encoded."""
    if not path:
        return "/"
    path = path.split("?", 1)[0].split("#", 1)[0]
    out = []
    for seg in path.split("/"):
        decoded = _decode(seg)
        masked = mask_text(decoded)
        if masked == decoded and not _CTRL.search(decoded):
            out.append(seg)
        else:
            out.append(quote(_CTRL.sub("", masked), safe="{}!$&'()*+,;=:@~-._"))
    result = "/".join(out)
    if not result.startswith("/"):
        result = "/" + result
    return result[:MAX_PATH]


def query_names(query: str | None) -> list[str]:
    """Names of the query parameters only, masked and capped. Values are never returned. A part
    without "=" (e.g. '?someone@example.com') is not a name: it becomes the single placeholder
    {bare}, so its text is never kept."""
    names: set[str] = set()
    for part in re.split(r"[&;]", query or ""):
        if not part:
            continue
        if "=" not in part:
            names.add(BARE_QUERY)
            continue
        name = _CTRL.sub("", mask_text(_decode(unquote_plus(part.split("=", 1)[0])))).strip()
        if name:
            names.add(name[:MAX_QUERY_NAME])
    return sorted(names)[:MAX_QUERY_NAMES]


# ---- public routes ------------------------------------------------------------------------------
# Exact top-level routes published as they are (the listener's own pages and common probe targets).
KNOWN_FILES = frozenset({
    "/", "/mcp", "/a2a", "/sse", "/llms.txt", "/llms-full.txt", "/robots.txt", "/openapi.json", "/privacy",
    "/healthz", "/favicon.ico", "/sitemap.xml", "/index.html", "/.env", "/.git", "/wp-login.php",
    "/xmlrpc.php", "/ads.txt", "/humans.txt",
})
# First path segments kept (deeper paths become /<segment>/*). Anything else becomes /{other}.
KNOWN_SEGMENTS = frozenset({
    "mcp", "a2a", "sse", "messages", "api", "v1", "data", ".git", ".env", "wp-admin", "wp-content",
    "wp-includes", "admin", "login", "static", "assets",
})
# Registered or widely probed /.well-known/ names; others become /.well-known/{other}.
WELL_KNOWN = frozenset({
    "agent.json", "agent-card.json", "ai-plugin.json", "mcp.json", "mcp", "mcp-configuration",
    "security.txt", "oauth-authorization-server", "oauth-protected-resource", "openid-configuration",
    "jwks.json", "apple-app-site-association", "assetlinks.json", "change-password", "host-meta",
    "nodeinfo", "webfinger", "robots.txt", "llms.txt", "gpc.json", "did.json", "acme-challenge",
})
# Query parameter names that may be published (none of our public endpoints takes any).
PUBLIC_QUERY_NAMES: frozenset[str] = frozenset()


def _via_channels() -> frozenset[str]:
    try:
        from observatory.discovery import VIA_CHANNELS
        return frozenset(VIA_CHANNELS)
    except Exception:  # pragma: no cover - discovery always importable in this package
        return frozenset()


def public_route(path: str | None) -> str:
    """Normalised route for the public files: a known route, /<known segment>/*, or /{other}.
    Idempotent, so already-normalised values pass through unchanged. A missing path is /{other}."""
    if not path:
        return "/" + OTHER
    p = mask_path(path)
    if len(p) > 1:
        p = p.rstrip("/") or "/"
    low = p.lower()
    if low in KNOWN_FILES:
        return low
    segs = low.split("/")
    first, rest = segs[1], segs[2:]
    if first == ".well-known":
        if not rest:
            return "/.well-known"
        name = rest[0]
        return "/.well-known/" + (name if name in WELL_KNOWN and len(rest) == 1 else OTHER)
    if first == "via":
        if len(rest) == 1 and rest[0] in _via_channels():
            return "/via/" + rest[0]
        return "/via/" + OTHER
    if first == "data":
        return "/data/*"
    if first in KNOWN_SEGMENTS:
        return f"/{first}/*" if rest else f"/{first}"
    return "/" + OTHER


def public_query_names(names) -> list[str]:
    """Query names that may appear in public files (only our own endpoints' parameters)."""
    return sorted(n for n in (names or []) if n in PUBLIC_QUERY_NAMES)
