"""
dfm.py — standalone, fast DFM-only check for the customer-facing quote flow.
================================================================================
CustomerHomePage.tsx calls this before upload, for immediate per-file feedback
(the DFM Analysis panel in InlinePartCard.tsx). See dfm_engine.py's docstring
for why this exists as its own backend route rather than the browser calling
apps/dfm directly.

No rate limiting here initially, matching /api/files/upload's old precedent.
Updated 2026-09-25: Added in-memory token bucket and streaming body size
enforcement (Issue #199) to prevent compute/memory exhaustion attacks.
"""

import logging
from typing import Optional

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, status, Request, Depends

from app.services.dfm_engine import (
    analyze_with_dfm_engine,
    analyze_raw_with_dfm_engine,
    DfmComplexityNotice,
    DfmFileRejected,
)
from app.api.core.rate_limit import ComputeRateLimit
from app.api.core.upload_limits import read_upload_capped, MAX_UPLOAD_BYTES, FILE_TOO_LARGE_MESSAGE
from app.api.core.errors import server_error

router = APIRouter()
logger = logging.getLogger("uvicorn")

# The shared upload limit (30 MB, under Cloud Run's 32 MiB request cap); see
# app/api/core/upload_limits.py.
MAX_FILE_SIZE = MAX_UPLOAD_BYTES

UNREADABLE_STL_MESSAGE = (
    "This file couldn't be read as an STL. Check that it's a valid STL and upload it again."
)


@router.post("/analyze", dependencies=[Depends(ComputeRateLimit("preview", 60))])
async def analyze_dfm(
    request: Request,
    file: UploadFile = File(...),
    # None = let apps/dfm resolve thresholds from materialKey. Without a
    # material the legacy defaults (45 deg / 2 mm) still apply.
    overhangThreshold: Optional[float] = Form(None),
    thinWallLimit: Optional[float] = Form(None),
    autoOrient: bool = Form(True),
    materialKey: Optional[str] = Form(None),
    rotationXDeg: float = Form(0.0),
    rotationYDeg: float = Form(0.0),
    rotationZDeg: float = Form(0.0),
    # True: apps/dfm's own report shape, as the part card renders it (#340).
    # False: the legacy adapted shape this route always returned.
    raw: bool = Form(False),
    processFamily: str = Form(
        "fdm",
        description="e.g. 'fdm', 'sla', 'sls', 'mjf' — routes to the correct per-process DFM checks",
    ),
):
    if not file.filename or not file.filename.lower().endswith(".stl"):
        raise HTTPException(status_code=400, detail="Only STL files are supported.")



    content = await read_upload_capped(file, MAX_FILE_SIZE, FILE_TOO_LARGE_MESSAGE, request.headers.get("content-length"))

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

    if materialKey is None:
        overhangThreshold = 45.0 if overhangThreshold is None else overhangThreshold
        thinWallLimit = 2.0 if thinWallLimit is None else thinWallLimit

    analyze = analyze_raw_with_dfm_engine if raw else analyze_with_dfm_engine
    try:
        return await analyze(
            content,
            file.filename,
            file.content_type or "application/octet-stream",
            overhangThreshold,
            thinWallLimit,
            autoOrient,
            process_family=processFamily,
            material_key=materialKey,
            rotation_x_deg=rotationXDeg,
            rotation_y_deg=rotationYDeg,
            rotation_z_deg=rotationZDeg,
        )
    except DfmComplexityNotice as e:
        if e.code == "FILE_TOO_LARGE":
            raise HTTPException(
                status_code=413,
                detail=FILE_TOO_LARGE_MESSAGE,
            )
        raise HTTPException(
            status_code=422,
            detail={
                "code": e.code,
                "message": str(e),
                "triangleCount": e.triangle_count,
                "limit": e.limit,
                "requiresManualReview": True,
            },
        )
    except DfmFileRejected:
        # The engine could not read the file. A fixed message, so nothing
        # the engine says reaches the caller even if its wording changes.
        logger.warning("DFM engine rejected the uploaded file", exc_info=True)
        raise HTTPException(status_code=400, detail=UNREADABLE_STL_MESSAGE)
    except RuntimeError:
        # A 5xx, network error or open circuit. The exception names the DFM
        # service's address and can carry its response body: server_error
        # logs it and sends the caller a fixed message.
        raise server_error(502, "Could not check this part for printing problems")
