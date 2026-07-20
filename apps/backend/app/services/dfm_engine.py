"""
dfm_engine.py — calls apps/dfm-v2 (the live DFM engine) and adapts its response.
================================================================================
Shared by upload.py's best-effort DFM check (part of the combined
upload+slice+dfm flow, whose dfm result the frontend doesn't actually read
today) and the standalone /api/dfm/analyze endpoint (the fast, DFM-only check
CustomerHomePage.tsx calls before upload, for immediate UI feedback).

The standalone route exists specifically so the browser never has to call
apps/dfm-v2 directly: dfm-v2's public per-IP rate limit (meant to blunt
anonymous abuse of the public /dfm-check tool) would otherwise throttle real
customer uploads the same way, and a shared secret can't safely live in
frontend JS to exempt it there. Routing through apps/backend lets this reuse
the same internal-key exemption upload.py already relies on.
"""

import os

import httpx

from app.services.dfm_adapter import adapt_dfm_v2_to_legacy_shape


async def analyze_with_dfm_engine(
    content: bytes,
    filename: str,
    content_type: str = "application/octet-stream",
    overhang_threshold: float = 45.0,
    thin_wall_limit: float = 2.0,
    auto_orient: bool = True,
    timeout: float = 120.0,
) -> dict:
    """Calls apps/dfm-v2's /analyze with the internal-key exemption and
    returns the adapted, legacy-shaped result. Always raises RuntimeError
    with a fully-formed message on failure — callers decide whether that's
    fatal or best-effort."""
    dfm_url = os.environ.get("DFM_V2_SERVICE_URL", "http://localhost:8006")
    files = {"file": (filename, content, content_type)}
    data = {
        "overhangThreshold": str(overhang_threshold),
        "thinWallLimit": str(thin_wall_limit),
        "autoOrient": str(auto_orient),
    }
    headers = {"X-Internal-Key": os.environ.get("DFM_V2_INTERNAL_KEY", "")}

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{dfm_url}/analyze", files=files, data=data, headers=headers, timeout=timeout
            )
    except Exception as e:
        raise RuntimeError(f"DFM service unreachable: {e}")

    if response.status_code != 200:
        raise RuntimeError(f"DFM service returned {response.status_code}: {response.text}")

    return adapt_dfm_v2_to_legacy_shape(response.json())
