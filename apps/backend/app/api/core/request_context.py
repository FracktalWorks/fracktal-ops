"""
request_context.py — per-request correlation id.

No cross-service observability existed before this: a single customer
request touches this backend, slicer-service, and apps/dfm, and there was
no way to line up one customer's log lines across all three. This adds a
UUID4 request id, generated (or reused, if the caller already supplies
one) per incoming request, available everywhere in this backend's log
output via RequestIDLogFilter, and forwarded as `X-Request-ID` on every
outbound call to slicer-service/DFM so those services' own logs (if they
choose to echo the header back into their own log lines) can be
correlated to the same originating request.

Simple ASGI middleware + a contextvar for the log-formatting side, per
the standard FastAPI pattern — no new dependency, nothing distributed
(this backend is single-instance, same as the login rate limiter in
auth.py and the circuit breaker in circuit_breaker.py).
"""

import contextvars
import logging
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp

REQUEST_ID_HEADER = "X-Request-ID"

# Default "-" (not None) so a log line emitted outside any request (e.g.
# at startup) renders cleanly instead of "[req=None] ...".
request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default="-"
)


def get_request_id() -> str:
    """Current request's correlation id, or "-" outside a request."""
    return request_id_ctx.get()


def outbound_request_id_header() -> dict:
    """Header dict to merge into any outbound httpx call to slicer-service
    or apps/dfm, so a single customer request can be traced across all
    three services' logs. Empty dict outside a request context (nothing
    to forward), so this is always safe to unconditionally ** into a
    headers dict."""
    rid = request_id_ctx.get()
    return {REQUEST_ID_HEADER: rid} if rid and rid != "-" else {}


class RequestIDLogFilter(logging.Filter):
    """Prepends the current request's correlation id to every log
    record's message, e.g. "[req=3f9a1c2b-...] Slicer failed: ...".
    Mutates the message itself (rather than adding a %(request_id)s
    formatter field) so this works regardless of whatever Formatter ends
    up attached to the logger — this app never configures its own
    logging.Formatter, it relies entirely on uvicorn's default, which
    this filter doesn't need to know or care about.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        rid = request_id_ctx.get()
        if rid and rid != "-":
            record.msg = f"[req={rid}] {record.msg}"
        return True


def install_request_id_logging() -> None:
    """Attach the filter once, at startup, to the "uvicorn" logger — the
    single logger name every module in this backend uses
    (logging.getLogger("uvicorn"), same convention upload.py established).
    Idempotent: adding the same filter instance twice would double-prefix
    messages, so this guards against being called more than once (e.g. a
    module reimport under the test runner).
    """
    target_logger = logging.getLogger("uvicorn")
    if not any(isinstance(f, RequestIDLogFilter) for f in target_logger.filters):
        target_logger.addFilter(RequestIDLogFilter())


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Generates (or reuses an inbound) request id, makes it available via
    request_id_ctx for the lifetime of the request (including to
    background-adjacent code running under the same task), and echoes it
    back as a response header so a client/proxy can also correlate."""

    def __init__(self, app: ASGIApp):
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get(REQUEST_ID_HEADER)
        request_id = incoming or str(uuid.uuid4())
        token = request_id_ctx.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_ctx.reset(token)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
