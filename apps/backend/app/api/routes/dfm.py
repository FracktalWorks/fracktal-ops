"""
dfm.py — standalone, fast DFM-only check for the customer-facing quote flow.
================================================================================
CustomerHomePage.tsx calls this before upload, for immediate per-file feedback
(the DFM Analysis panel in InlinePartCard.tsx). See dfm_engine.py's docstring
for why this exists as its own backend route rather than the browser calling
apps/dfm directly.

No rate limiting here initially, matching /api/files/upload's old precedent.
Updated 2026-09-25: Added per-IP Redis token bucket and streaming body size
enforcement (Issue #199) to prevent compute/memory exhaustion attacks.
"""

import logging

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, status, Request, Depends

from app.services.dfm_engine import analyze_with_dfm_engine
from app.api.core.rate_limit import check_compute_rate_limit

router = APIRouter()
logger = logging.getLogger("uvicorn")

MAX_FILE_SIZE = 50 * 1000 * 1000  # 50MB (decimal, matching Supabase's real bucket cap) — see upload.py's matching constant for why


@router.post("/analyze", dependencies=[Depends(check_compute_rate_limit)])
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

    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_PAYLOAD_TOO_LARGE,
            detail=f"Content-Length exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB."
        )

    content = b""
    while chunk := await file.read(1024 * 1024):
        content += chunk
        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=status.HTTP_413_PAYLOAD_TOO_LARGE,
                detail=f"File exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB."
            )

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
