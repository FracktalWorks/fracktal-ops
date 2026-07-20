"""
Simple in-memory per-IP rate limiter.
================================================================================
This is a public, unauthenticated, anonymous-upload service — needs *some*
abuse protection before it's linked anywhere. Deliberately not Redis-backed:
this service stays infra-light (numReplicas: 1 in railway.json), so an
in-process sliding window is sufficient today. If this ever runs multiple
replicas, the limit becomes per-replica rather than global — worth revisiting
then, not before.

Since apps/backend now calls this service as the live DFM engine for every
real customer/internal upload (DFM Checker Phase 2 consolidation), that
traffic needs to bypass the per-IP limit — otherwise every real upload shares
apps/backend's one server IP and the whole company trips the anonymous-abuse
limit after ~10 uploads/minute. Trusted callers send a shared-secret header
instead of relying on IP allowlisting (Railway's outbound IPs for
service-to-service calls aren't stable enough to allowlist reliably across
local/staging/prod).
"""

import os
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

# 10 requests per 60 seconds per IP is generous for a human clicking through
# a checker tool, and restrictive enough to blunt naive scripted abuse.
WINDOW_SECONDS = 60
MAX_REQUESTS_PER_WINDOW = 10

# Only the upload-driven endpoints need limiting — /health should always be
# reachable for uptime checks regardless of client traffic.
_LIMITED_PATHS = {
    "/analyze", "/overhang", "/thin-walls", "/manifold", "/cavity",
    "/build-volume", "/auto-orient",
}

# Unset by default — fails closed. If this is ever unset on a deployed
# instance (e.g. a misconfigured Railway env), every caller falls through to
# normal IP-based limiting rather than accidentally exempting everyone.
_INTERNAL_KEY = os.environ.get("DFM_V2_INTERNAL_KEY")


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = Lock()

    async def dispatch(self, request: Request, call_next):
        if request.url.path not in _LIMITED_PATHS:
            return await call_next(request)

        if _INTERNAL_KEY and request.headers.get("x-internal-key") == _INTERNAL_KEY:
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()

        with self._lock:
            hits = self._hits[client_ip]
            while hits and now - hits[0] > WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= MAX_REQUESTS_PER_WINDOW:
                return JSONResponse(
                    status_code=429,
                    content={"detail": f"Rate limit exceeded — max {MAX_REQUESTS_PER_WINDOW} requests per {WINDOW_SECONDS}s. Try again shortly."},
                )
            hits.append(now)

        return await call_next(request)
