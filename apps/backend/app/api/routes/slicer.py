import os
import hashlib
import json
import logging
from typing import Any, Optional, Tuple
import httpx
from fastapi import APIRouter, Request, HTTPException, status, UploadFile, File, Depends
from app.api.core.rate_limit import check_compute_rate_limit
from app.api.core.db import db
from prisma.models import SliceCache
from prisma import Json, types
from app.services.circuit_breaker import SLICER_SERVICE_BREAKER, CircuitOpenError
from app.api.core.request_context import outbound_request_id_header
from app.api.core.gcp_auth import get_cloud_run_identity_token

router = APIRouter()
logger = logging.getLogger("uvicorn")

# Part of every slice-cache key. The key used to be only file-hash + config, so
# a slicer-service change that alters what a slice returns (issue #246 gate 2)
# left every previously cached preview serving the OLD numbers forever -- while
# the same part, uploaded fresh, got the new ones: one part, two different
# prices. BUMP THIS whenever slicer-service's output for the same input
# changes (machine-class settings / CLI scoping in cura_command.py, mesh
# grounding, material handling, ...). Old rows are then simply never hit
# again; they stay in the slice_cache table (nothing deletes them -- see
# docs/GCP-CLOUD-RUN-DEPLOY.md §4 "Redeploying slicer-service" for an optional
# cleanup) and can be removed at leisure. Overridable per environment for an
# emergency invalidation without a code change.
#
# DEPLOY ORDER MATTERS: redeploy slicer-service FIRST, then ship the backend
# that carries the new version. The other way round, the new backend fills
# the cache under the NEW key with the OLD slicer's output, and nothing ever
# expires those rows -- the exact stale-number bug this version exists to
# prevent. If the backend does go out first, set SLICER_CACHE_VERSION to a
# fresh value (or bump this default) after the slicer is live.
#   fc1-v2 = FC-1 machine-class settings (#228/#243) + mesh grounding (#255)
SLICER_CACHE_VERSION = os.environ.get("SLICER_CACHE_VERSION", "fc1-v2")


def build_slice_cache_key(file_hash: str, config_json_str: str) -> str:
    """sha256 of slicer version + file hash + canonical config JSON."""
    raw = f"{SLICER_CACHE_VERSION}|{file_hash}|{config_json_str}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

MAX_FILE_SIZE = 50 * 1000 * 1000  # 50MB

@router.post("/analyze", dependencies=[Depends(check_compute_rate_limit)])
async def analyze_slicer(
    request: Request,
    file: UploadFile = File(...)
) -> dict[str, Any]:
    """
    Proxy to slicer-service /analyze with caching.
    """
    form_data = await request.form()
    
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_PAYLOAD_TOO_LARGE,
            detail=f"Content-Length exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB."
        )

    file_bytes = b""
    while chunk := await file.read(1024 * 1024):
        file_bytes += chunk
        if len(file_bytes) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=status.HTTP_413_PAYLOAD_TOO_LARGE,
                detail=f"File exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB."
            )
    file_hash = hashlib.sha256(file_bytes).hexdigest()
    
    # Extract config params, ignoring the file itself
    config_params = {}
    for key, value in form_data.items():
        if key != "file":
            config_params[key] = value
            
    # Deterministic JSON string
    config_json_str = json.dumps(config_params, sort_keys=True)
    cache_key = build_slice_cache_key(file_hash, config_json_str)
    
    # Check cache
    cached = await db.slicecache.find_unique(where={"cacheKey": cache_key})
    if cached:
        logger.info(f"Slice cache hit for key {cache_key[:8]}...")
        try:
            await db.slicecache.update(
                where={"id": cached.id},
                data={"hitCount": {"increment": 1}}
            )
        except Exception as e:
            logger.error(f"Failed to update slice cache hit count: {e}")
        # Reconstruct the response in the SAME shape a cache miss returns
        # (AnalyzeResponse{geometry, slicer} — apps/slicer-service/models.py)
        # — a flat, ungeometried shape here previously broke every
        # downstream consumer of a cache hit (they read analysis.geometry/
        # analysis.slicer, which didn't exist on that shape at all).
        return {
            "cached": True,
            "geometry": {
                "volumeMm3": cached.volumeMm3,
                "surfaceAreaMm2": cached.surfaceAreaMm2,
                "boundingBox": [cached.boundingBoxX, cached.boundingBoxY, cached.boundingBoxZ],
                "triangleCount": cached.triangleCount,
                "isManifold": cached.isManifold,
            },
            "slicer": {
                "printTimeSeconds": cached.printTimeSeconds,
                "filamentGrams": cached.filamentGrams,
                "filamentMeters": cached.filamentMeters,
                "filamentVolumeMm3": cached.filamentVolumeMm3,
                "massGrams": cached.filamentGrams,
                "layers": cached.layers,
                "supportVolumeMm3": cached.supportVolumeMm3,
                "infillVolumeMm3": cached.infillVolumeMm3,
                "shellVolumeMm3": cached.shellVolumeMm3,
                "wallTimeS": cached.wallTimeS,
                "infillTimeS": cached.infillTimeS,
                "supportTimeS": cached.supportTimeS,
                "skirtTimeS": cached.skirtTimeS,
            },
        }
        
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
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))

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
                if resp.status_code == 422:
                    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail)
                if resp.status_code == 400:
                    raise HTTPException(status.HTTP_400_BAD_REQUEST, detail)
                raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Slicer service failed: {detail}")
                
            slicer_result = resp.json()
            SLICER_SERVICE_BREAKER.record_success()
    except HTTPException:
        raise
    except Exception as e:
        # A genuine transport-level failure (connection refused, DNS,
        # timeout) — not the resp.status_code != 200 branch above, which
        # already records its own failure/success and raises its own
        # HTTPException before this except block would ever see it.
        SLICER_SERVICE_BREAKER.record_failure()
        logger.exception("Failed to connect to slicer-service")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Could not connect to slicer: {str(e)}")
        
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

    try:
        bounding_box = geometry.get("boundingBox") or [None, None, None]
        cache_data: types.SliceCacheCreateInput = {
            "cacheKey": cache_key,
            "fileHash": file_hash,
            "configJson": Json(config_params),
            "volumeMm3": geometry.get("volumeMm3"),
            "surfaceAreaMm2": geometry.get("surfaceAreaMm2"),
            "boundingBoxX": bounding_box[0] if len(bounding_box) > 0 else None,
            "boundingBoxY": bounding_box[1] if len(bounding_box) > 1 else None,
            "boundingBoxZ": bounding_box[2] if len(bounding_box) > 2 else None,
            "triangleCount": geometry.get("triangleCount"),
            "isManifold": geometry.get("isManifold"),
            "printTimeSeconds": slicer_stats.get("printTimeSeconds", 0.0),
            "filamentGrams": slicer_stats.get("filamentGrams", 0.0),
            "filamentMeters": slicer_stats.get("filamentMeters", 0.0),
            "filamentVolumeMm3": slicer_stats.get("filamentVolumeMm3", 0.0),
            "layers": slicer_stats.get("layers", 0),
            "supportVolumeMm3": slicer_stats.get("supportVolumeMm3", 0.0),
            "infillVolumeMm3": slicer_stats.get("infillVolumeMm3", 0.0),
            "shellVolumeMm3": slicer_stats.get("shellVolumeMm3", 0.0),
            "wallTimeS": slicer_stats.get("wallTimeS", 0.0),
            "infillTimeS": slicer_stats.get("infillTimeS", 0.0),
            "supportTimeS": slicer_stats.get("supportTimeS", 0.0),
            "skirtTimeS": slicer_stats.get("skirtTimeS", 0.0),
        }
        await db.slicecache.create(data=cache_data)
    except Exception as e:
        # Don't fail the request if cache save fails
        logger.error(f"Failed to save slice result to cache: {e}")
        
    slicer_result["cached"] = False
    return slicer_result
