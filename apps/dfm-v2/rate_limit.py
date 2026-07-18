"""
Simple in-memory per-IP rate limiter.
================================================================================
This is a public, unauthenticated, anonymous-upload service — needs *some*
abuse protection before it's linked anywhere. Deliberately not Redis-backed:
this service stays infra-light (numReplicas: 1 in railway.json), so an
in-process sliding window is sufficient today. If this ever runs multiple
replicas, the limit becomes per-replica rather than global — worth revisiting
then, not before.
"""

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


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = Lock()

    async def dispatch(self, request: Request, call_next):
        if request.url.path not in _LIMITED_PATHS:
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
