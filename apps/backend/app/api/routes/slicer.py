import os
import hashlib
import json
import logging
import re
from typing import Any, Optional, Tuple
import httpx
from fastapi import APIRouter, Request, HTTPException, status, UploadFile, File, Depends
from app.api.core.rate_limit import ComputeRateLimit
from app.api.core.upload_limits import read_upload_capped, MAX_UPLOAD_BYTES, FILE_TOO_LARGE_MESSAGE
from app.services.circuit_breaker import SLICER_SERVICE_BREAKER, CircuitOpenError
from app.api.core.request_context import outbound_request_id_header
from app.api.core.gcp_auth import get_cloud_run_identity_token
from app.api.core.errors import server_error

router = APIRouter()
logger = logging.getLogger("uvicorn")

# The key, its slicer version and the read/write live in
# services/slice_cache.py, shared with /pricing/calculate.
from app.services import slice_cache
from app.services.slice_cache import SLICER_CACHE_VERSION, build_slice_cache_key  # noqa: F401
from app.services import slice_outcomes

# The shared upload limit (30 MB, under Cloud Run's 32 MiB request cap); see
# app/api/core/upload_limits.py.
MAX_FILE_SIZE = MAX_UPLOAD_BYTES

_SLICE_FAILED_MESSAGE = "Could not slice this part. Please try again."
# An absolute filesystem path (/a/b..., C:\...) in slicer-service's error text.
_SERVER_PATH = re.compile(r"(?<![\w.])/(?:[\w.\-]+/)+|[A-Za-z]:\\")

@router.post("/analyze", dependencies=[Depends(ComputeRateLimit("preview", 60))])
async def analyze_slicer(
    request: Request,
    file: UploadFile = File(...)
) -> dict[str, Any]:
    """
    Proxy to slicer-service /analyze with caching.
    """
    form_data = await request.form()
    


    file_bytes = await read_upload_capped(file, MAX_FILE_SIZE, FILE_TOO_LARGE_MESSAGE, request.headers.get("content-length"))
    file_hash = hashlib.sha256(file_bytes).hexdigest()
    
    # Extract config params, ignoring the file itself
    config_params = {}
    for key, value in form_data.items():
        if key != "file":
            config_params[key] = value
            
    # Deterministic JSON string
    config_json_str = json.dumps(config_params, sort_keys=True)
    cache_key = build_slice_cache_key(file_hash, config_json_str)
    
    cached = await slice_cache.lookup(cache_key)
    if cached:
        logger.info(f"Slice cache hit for key {cache_key[:8]}...")
        return {"cached": True, **cached}

    # Cache miss: proxy to slicer-service
    logger.info(f"Slice cache miss for key {cache_key[:8]}... Forwarding to slicer-service")
    slicer_url = os.environ.get("SLICER_SERVICE_URL", "http://localhost:8002")
    analyze_url = f"{slicer_url}/analyze"

    # Circuit breaker: shared with upload.py/pricing.py's own slicer-service
    # calls -- fail fast with a clear 503 instead of waiting out the full
    # timeout once slicer-service is known to be down.
    try:
        SLICER_SERVICE_BREAKER.before_call()
    except CircuitOpenError as e:
        logger.error(f"Slicer call for key {cache_key[:8]} skipped — {e}")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Slicing is temporarily unavailable. Please try again in a moment.",
        )

    try:
        async with httpx.AsyncClient(timeout=300.0) as client:
            files_data = {"file": (file.filename, file_bytes, file.content_type)}
            data = config_params

            headers = outbound_request_id_header()
            token = get_cloud_run_identity_token(slicer_url)
            if token:
                headers["Authorization"] = f"Bearer {token}"

            resp = await client.post(
                analyze_url, files=files_data, data=data,
                headers=headers,
            )
            if resp.status_code != 200:
                if slice_outcomes.is_part_timeout(resp.status_code):
                    # Slicer timeout is part complexity, not a service outage
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, slice_outcomes.TOO_COMPLEX_MESSAGE)
                if resp.status_code >= 500:
                    SLICER_SERVICE_BREAKER.record_failure()
                logger.error(f"Slicer service error: {resp.status_code} {resp.text}")
                # A real error from slicer-service itself (FastAPI) is JSON
                # with a "detail" field. A platform-level failure (the
                # hosting platform's own 502 proxy page while the service is
                # restarting) is a full HTML document instead -- previously
                # passed straight through as the error message, dumping a
                # wall of raw HTML + base64 font data into the customer-
                # facing UI. Found live
                # 2026-08-19 during a real slicer-service restart.
                try:
                    detail = resp.json().get("detail") or resp.text
                except ValueError:
                    detail = f"Slicer service is temporarily unavailable (HTTP {resp.status_code}). Please try again in a moment."
                if resp.status_code == 413:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, FILE_TOO_LARGE_MESSAGE)
                if resp.status_code == 415:
                    raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Unsupported 3D file format. Please upload a valid STL or OBJ file.")
                clean_detail = str(detail)
                if "Command:" in clean_detail or "/tmp/" in clean_detail or "CuraEngine" in clean_detail:
                    if "finish" in clean_detail.lower() or "timeout" in clean_detail.lower() or "too long" in clean_detail.lower():
                        clean_detail = slice_outcomes.TOO_COMPLEX_MESSAGE
                    else:
                        clean_detail = "CuraEngine error: slice failed. Our engineers will review it."
                elif _SERVER_PATH.search(clean_detail):
                    # e.g. a profile-resolution error naming the service's
                    # own directories. Logged above.
                    clean_detail = _SLICE_FAILED_MESSAGE
                if resp.status_code == 422:
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, clean_detail)
                if resp.status_code == 400:
                    raise HTTPException(status.HTTP_400_BAD_REQUEST, clean_detail)
                # Any other status: slicer-service's own text can be a raw
                # exception message (paths, commands, library errors). It is
                # logged above; the caller gets a fixed message.
                if clean_detail == slice_outcomes.TOO_COMPLEX_MESSAGE:
                    raise HTTPException(
                        status.HTTP_500_INTERNAL_SERVER_ERROR,
                        f"Slicer service failed: {slice_outcomes.TOO_COMPLEX_MESSAGE}",
                    )
                raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, _SLICE_FAILED_MESSAGE)
                
            slicer_result = resp.json()
            SLICER_SERVICE_BREAKER.record_success()
    except HTTPException:
        raise
    except Exception:
        # A genuine transport-level failure (connection refused, DNS,
        # timeout) — not the resp.status_code != 200 branch above, which
        # already records its own failure/success and raises its own
        # HTTPException before this except block would ever see it.
        SLICER_SERVICE_BREAKER.record_failure()
        logger.exception("Failed to connect to slicer-service")
        raise server_error(500, "Could not connect to slicer")
        
    # Save to cache. slicer_result is the raw AnalyzeResponse from
    # slicer-service — {"geometry": {...}, "slicer": {...}} — NOT a flat
    # dict, so every field below must be read from the right sub-object.
    # (Previously read slicer_result.get(key) directly, which always hit
    # the per-call default since none of these keys exist at the top
    # level — every cached row silently stored zeros regardless of the
    # real slice result, until this fix.)
    geometry = slicer_result.get("geometry") or {}
    slicer_stats = slicer_result.get("slicer") or {}
    if not geometry and not slicer_stats:
        # slicer-service returned something that isn't a real
        # AnalyzeResponse (empty/malformed body reaching this point despite
        # a 200). Two things must both be true here, not just one:
        # don't cache a poisoned zero-value row that every future identical
        # request would silently replay forever (already handled below by
        # skipping the cache write) — AND don't hand this malformed body
        # back to the caller as if it were a real 200. Every frontend
        # consumer treats a 200 here as a guarantee that .geometry and
        # .slicer both exist (InlinePartCard.tsx reads
        # slicerResult.slicer.filamentGrams with no further guard) — a
        # previous version of this fix returned the malformed body
        # as-is, which stopped the cache poisoning but crashed the whole
        # component instead (TypeError: Cannot read properties of
        # undefined, reading 'filamentGrams'), found live 2026-08-06.
        logger.error(
            f"Slicer response for cache key {cache_key[:8]} had neither "
            f"'geometry' nor 'slicer' — not caching, and not returning it "
            f"as a fake success. Raw keys: {list(slicer_result.keys())!r}"
        )
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Slicer service returned an incomplete response (missing geometry/slicer data).",
        )

    await slice_cache.store(cache_key, file_hash, config_params, slicer_result)

    slicer_result["cached"] = False
    return slicer_result
