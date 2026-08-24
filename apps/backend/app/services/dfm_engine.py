"""
dfm_engine.py — calls apps/dfm (the DFM engine) and adapts its response.
================================================================================
Shared by upload.py's best-effort DFM check (part of the combined
upload+slice+dfm flow, whose dfm result the frontend doesn't actually read
today) and the standalone /api/dfm/analyze endpoint (the fast, DFM-only check
CustomerHomePage.tsx calls before upload, for immediate UI feedback).

The standalone route exists specifically so the browser never has to call
apps/dfm directly: its public per-IP rate limit (meant to blunt anonymous
abuse of the public /dfm-check tool) would otherwise throttle real customer
uploads the same way, and a shared secret can't safely live in frontend JS to
exempt it there. Routing through apps/backend lets this reuse the same
internal-key exemption upload.py already relies on.
"""

import logging
import os
from typing import Optional

import httpx

from app.services.dfm_adapter import adapt_dfm_response_to_legacy_shape
from app.services.circuit_breaker import DFM_SERVICE_BREAKER, CircuitOpenError
from app.api.core.request_context import outbound_request_id_header

logger = logging.getLogger("uvicorn")


async def analyze_with_dfm_engine(
    content: bytes,
    filename: str,
    content_type: str = "application/octet-stream",
    overhang_threshold: float = 45.0,
    thin_wall_limit: float = 2.0,
    auto_orient: bool = True,
    timeout: float = 120.0,
    trapped_volume_limit: float = 1000.0,
    powder_escape_limit: float = 3.0,
    material_key: Optional[str] = None,
) -> dict:
    """Calls apps/dfm's /analyze with the internal-key exemption and
    returns the adapted, legacy-shaped result. Always raises RuntimeError
    with a fully-formed message on failure — callers decide whether that's
    fatal or best-effort.

    material_key (added 2026-08-20, groundwork only — no live caller passes
    it yet): forwarded as apps/dfm's own `materialKey` form field, which
    resolves material-specific thin-wall/overhang thresholds there (see
    apps/dfm/material_thresholds.py) instead of the generic defaults. Every
    existing caller omits it and is unaffected — apps/dfm treats a missing
    materialKey exactly as before.

    A `clearance_limit` param used to live here too, sent as a
    `clearanceLimit` form field — removed 2026-08-20. apps/dfm/main.py's
    real /analyze signature never declared that field (or `powderEscapeLimit`,
    which is a separate, still-open gap — both were silently dropped by
    FastAPI's Form parsing on the receiving end), and the `clearance` DFM
    check itself was removed as a dead field on the pricing.py/dfm_policy.py
    side the same day — see dfm_policy.py's _BELOW_THRESHOLD_CHECKS comment
    for the full reasoning. Keeping a parameter here that named a check that
    no longer exists, wired to a field the receiving service never read
    anyway, wasn't worth preserving.
    """
    dfm_url = os.environ.get("DFM_SERVICE_URL", "http://localhost:8006")
    files = {"file": (filename, content, content_type)}
    data = {
        "overhangThreshold": str(overhang_threshold),
        "thinWallLimit": str(thin_wall_limit),
        "autoOrient": str(auto_orient),
        "powderEscapeLimit": str(powder_escape_limit) if powder_escape_limit is not None else None,
        "materialKey": material_key,
    }
    # Filter out None values
    data = {k: v for k, v in data.items() if v is not None}
    headers = {
        "X-Internal-Key": os.environ.get("DFM_INTERNAL_KEY", ""),
        **outbound_request_id_header(),
    }

    # Circuit breaker: after repeated consecutive failures, fail fast
    # instead of waiting out the full `timeout` on a service that's
    # already known to be down — this already turned one real DFM-service
    # outage into every in-flight backend request hanging for the full
    # timeout instead of failing fast (see CLAUDE.md's DFM incident note).
    try:
        DFM_SERVICE_BREAKER.before_call()
    except CircuitOpenError as e:
        logger.error(f"DFM call for {filename} skipped — {e}")
        raise RuntimeError(str(e))

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{dfm_url}/analyze", files=files, data=data, headers=headers, timeout=timeout
            )
    except Exception as e:
        DFM_SERVICE_BREAKER.record_failure()
        raise RuntimeError(f"DFM service unreachable: {e}")

    if response.status_code != 200:
        # A real DFM-Engine error is JSON with a "detail" field. A
        # platform-level failure (a proxy's own HTML error page while the
        # service restarts) is a full HTML document instead -- previously
        # passed straight through as the exception message. Same class of
        # bug fixed the same day in pricing.py/slicer.py's slicer-service
        # error handling.
        if response.status_code >= 500:
            # A 5xx (including a proxy's own restart page) means the
            # service itself is unhealthy -- counts toward the breaker.
            # A 4xx means the service is up and rejecting THIS request
            # (bad input), which isn't evidence the service is down.
            DFM_SERVICE_BREAKER.record_failure()
        try:
            detail = response.json().get("detail") or response.text
        except ValueError:
            detail = f"DFM service is temporarily unavailable (HTTP {response.status_code}). Please try again in a moment."
        raise RuntimeError(f"DFM service returned {response.status_code}: {detail}")

    DFM_SERVICE_BREAKER.record_success()
    return adapt_dfm_response_to_legacy_shape(response.json())
