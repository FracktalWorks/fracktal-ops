"""
dfm.py — standalone, fast DFM-only check for the customer-facing quote flow.
================================================================================
CustomerHomePage.tsx calls this before upload, for immediate per-file feedback
(the DFM Analysis panel in InlinePartCard.tsx). See dfm_engine.py's docstring
for why this exists as its own backend route rather than the browser calling
apps/dfm directly.

No rate limiting here, matching /api/files/upload's existing precedent (same
trust boundary — public, reachable pre-login for guest checkout — protected by
size/type validation rather than a per-IP throttle).
"""

import logging
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends, Request
from app.api.core.rate_limit import TokenBucketRateLimiter, rate_limiter
import os

from app.services.dfm_engine import analyze_with_dfm_engine

router = APIRouter()
logger = logging.getLogger("uvicorn")
MAX_FILE_SIZE = 50 * 1000 * 1000  # 50MB (decimal) — see upload.py's matching constant for why

DFM_LIMIT_CAPACITY = int(os.environ.get("DFM_RATE_LIMIT_CAPACITY", 10))
DFM_LIMIT_REFILL = float(os.environ.get("DFM_RATE_LIMIT_REFILL_PER_SECOND", 10.0 / 60.0))
dfm_limiter = TokenBucketRateLimiter(DFM_LIMIT_CAPACITY, DFM_LIMIT_REFILL)

@router.post("/analyze", dependencies=[Depends(rate_limiter(dfm_limiter, "DFM_INTERNAL_KEY"))])
async def analyze_dfm(
    request: Request,
    file: UploadFile = File(...),
    overhangThreshold: float = Form(45.0),
    thinWallLimit: float = Form(2.0),
    autoOrient: bool = Form(True),
    processFamily: str = Form(
        "fdm",
        description="e.g. 'fdm', 'sla', 'sls', 'mjf' — routes to the correct per-process DFM checks",
    ),
):
    if not file.filename or not file.filename.lower().endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported.")

    if request.headers.get("content-length"):
        try:
            if int(request.headers.get("content-length")) > MAX_FILE_SIZE:
                raise HTTPException(status_code=413, detail=f"File exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB.")
        except ValueError:
            pass

    chunks = []
    size = 0
    while chunk := await file.read(1024 * 1024):
        size += len(chunk)
        if size > MAX_FILE_SIZE:
            raise HTTPException(status_code=413, detail=f"File exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB.")
        chunks.append(chunk)
    content = b"".join(chunks)

    # analyze_with_dfm_engine() runs the same pre-load check, but checking
    # here too maps a too-complex or malformed file to a clear 422/400 for
    # this route instead of whatever error the engine path surfaces.
    from app.core.mesh_limits import check_mesh_complexity_preload, MeshTooComplexError
    try:
        check_mesh_complexity_preload(content)
    except MeshTooComplexError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        return await analyze_with_dfm_engine(
            content,
            file.filename,
            file.content_type or "application/octet-stream",
            overhangThreshold,
            thinWallLimit,
            autoOrient,
            process_family=processFamily,
        )
    except RuntimeError as e:
        logger.error(f"DFM analysis failed for {file.filename}: {e}")
        raise HTTPException(status_code=502, detail=str(e))
