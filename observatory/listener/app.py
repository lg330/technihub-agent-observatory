"""FastAPI wrapper around ListenerNode. Run: uvicorn observatory.listener.app:app --host 0.0.0.0 --port 8080"""
from __future__ import annotations

import os

from fastapi import FastAPI, Request
from fastapi.responses import Response

from ..core.sanitizer import Pseudonymizer
from ..core.sinks import sink_from_env
from .core import MAX_BODY_BYTES, IncomingRequest, ListenerNode, client_ip_from

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
}

TRUST_PROXY = os.environ.get("OBSERVATORY_TRUST_PROXY", "0") == "1"

app = FastAPI(title="TechniHub Agent Observatory listener", docs_url=None, redoc_url=None, openapi_url=None)
_feed_url = os.environ.get("OBSERVATORY_RADAR_FEED_URL", "").strip()
_feed = None
if _feed_url:
    from .radar_feed import RadarFeed
    _feed = RadarFeed(_feed_url)
node = ListenerNode(sink=sink_from_env(), pseudonymizer=Pseudonymizer(), feed=_feed)


async def _read_capped(request: Request) -> bytes:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            return body[: MAX_BODY_BYTES + 1]  # enough for the node to reject it
    return body


@app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
async def catch_all(request: Request, full_path: str) -> Response:
    headers = {k.lower(): v for k, v in request.headers.items()}
    peer = request.client.host if request.client else "0.0.0.0"
    url = request.url.path + (("?" + request.url.query) if request.url.query else "")
    incoming = IncomingRequest(
        method=request.method,
        url=url,
        client_ip=client_ip_from(peer, headers, TRUST_PROXY),
        headers=headers,
        body=await _read_capped(request),
    )
    reply = node.handle(incoming)
    return Response(content=reply.body, status_code=reply.status, media_type=reply.content_type,
                    headers={**SECURITY_HEADERS, **reply.headers})
