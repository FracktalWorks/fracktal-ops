import os
from pathlib import Path
import uuid
import hashlib
import logging
import asyncio
from typing import List, Optional, Tuple
import httpx
from fastapi import APIRouter, UploadFile, File, HTTPException, status, Request
from starlette.concurrency import run_in_threadpool
from app.api.core.supabase import supabase
from app.api.core.db import db
from app.services.dfm_engine import analyze_with_dfm_engine
from app.services.circuit_breaker import SLICER_SERVICE_BREAKER, CircuitOpenError
from app.api.core.request_context import outbound_request_id_header

from app.services.storage_service import storage_service

router = APIRouter()
logger = logging.getLogger("uvicorn")

# Global lock to serialize synchronous supabase-py storage uploads
# because its underlying httpx.Client is NOT thread-safe for concurrent usage.
UPLOAD_STORAGE_LOCK = asyncio.Lock()

ALLOWED_EXTENSIONS = {".stl", ".step", ".stp", ".3mf", ".obj", ".iges", ".igs"}
MAX_FILE_SIZE = 50 * 1000 * 1000  # 50MB (decimal, matching Supabase's real bucket file_size_limit=50000000 exactly) — must match every other cap: dfm.py, apps/slicer-service, apps/dfm, and every frontend client-side cap. Was 100MB until 2026-08-12; that number was never actually deliverable — the Supabase storage bucket itself has always capped uploads well below it, so anything between 50-100MB passed every app-layer check and then 413'd invisibly at the one layer that actually enforced a limit.
MAX_FILES_PER_UPLOAD = 50

# The live DFM thresholds — apps/dfm's own /analyze defaults (0.4mm) differ
# from these, so they must be passed explicitly on every call.
DFM_OVERHANG_THRESHOLD_DEG = 45.0
DFM_THIN_WALL_LIMIT_MM = 2.0


async def analyze_slicer(filename: str, content: bytes, content_type: str) -> Tuple[Optional[dict], Optional[str]]:
    slicer_url = os.environ.get("SLICER_SERVICE_URL", "http://localhost:8002")
    analyze_url = f"{slicer_url}/analyze"
    # Circuit breaker: shared with pricing.py/slicer.py's own slicer-service
    # calls -- after repeated consecutive failures, every caller fails fast
    # instead of each independently waiting out the full 300s timeout on a
    # service that's already known to be down.
    try:
        SLICER_SERVICE_BREAKER.before_call()
    except CircuitOpenError as e:
        logger.error(f"Slicer call for {filename} skipped — {e}")
        return None, str(e)
    try:
        async with httpx.AsyncClient() as client:
            files_data = {"file": (filename, content, content_type)}
            data = {
                # julia_250, not the bare "fdmprinter": the generic Cura root
                # definition lacks values the vendored quality profiles need
                # (fails with a roofing_layer_count error). julia_basic (the
                # previous default here) never had a real Fracktory-5
                # counterpart — julia_250 is its real replacement, added
                # 2026-08-08 alongside the rest of the real machine catalog.
                "printerId": os.environ.get("SLICER_DEFAULT_PRINTER_ID", "julia_250"),
                "infillPercent": "20",
                "layerHeight": "0.2"
            }
            # We might need a longer timeout since slicing can take some time
            response = await client.post(
                analyze_url, files=files_data, data=data, timeout=300.0,
                headers=outbound_request_id_header(),
            )
            if response.status_code == 200:
                SLICER_SERVICE_BREAKER.record_success()
                return response.json(), None
            else:
                if response.status_code >= 500:
                    SLICER_SERVICE_BREAKER.record_failure()
                return None, f"Slicer service returned {response.status_code}: {response.text}"
    except Exception as e:
        SLICER_SERVICE_BREAKER.record_failure()
        return None, f"Slicer service unreachable: {str(e)}"


async def analyze_dfm(filename: str, content: bytes, content_type: str, ext: str) -> Tuple[Optional[dict], Optional[str]]:
    """Forward STL files to the DFM engine (apps/dfm) for manufacturability
    analysis, via the shared analyze_with_dfm_engine() helper — this reuses
    the internal-key rate-limit exemption and the legacy-shape adapter, both
    of which a hand-rolled direct call here would silently lack."""
    if ext != ".stl":
        return None, None
    try:
        dfm_result = await analyze_with_dfm_engine(
            content, filename, content_type,
            DFM_OVERHANG_THRESHOLD_DEG, DFM_THIN_WALL_LIMIT_MM, True,
        )
        return dfm_result, None
    except RuntimeError as e:
        return None, str(e)


async def process_single_file(file: UploadFile, request: Request) -> dict:
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{ext}' not allowed. Allowed extensions: {', '.join(ALLOWED_EXTENSIONS)}"
        )

    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File {file.filename} exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB."
        )

    unique_filename = f"{uuid.uuid4()}{ext}"
    content_type = file.content_type or "application/octet-stream"

    # storage_service.store_file is a SYNCHRONOUS supabase-py call (no
    # native async client) -- called with no await/threadpool offload, it
    # blocks the whole single-process event loop for the full network
    # transfer of up to a 50MB upload, stalling every other in-flight
    # request on this backend for that duration. run_in_threadpool moves
    # the blocking call to Starlette's worker thread pool instead.
    # We use an asyncio.Lock here because supabase-py shares a single httpx.Client
    # which is NOT thread-safe for concurrent synchronous requests.
    async with UPLOAD_STORAGE_LOCK:
        success, err_msg = await run_in_threadpool(storage_service.store_file, unique_filename, content, content_type)
    if not success:
        status_code = status.HTTP_413_PAYLOAD_TOO_LARGE if (err_msg and ("413" in err_msg or "Payload too large" in err_msg or "maximum allowed size" in err_msg)) else status.HTTP_500_INTERNAL_SERVER_ERROR
        raise HTTPException(
            status_code=status_code,
            detail=f"Failed to store file {file.filename}: {err_msg}"
        )

    proxy_url = str(request.url_for("get_file", filename=unique_filename))

    # file.filename is Optional[str] per the UploadFile type — fall back to
    # the generated unique_filename (never None) so these calls don't pass
    # None through to code that assumes a real filename string.
    filename = file.filename or unique_filename

    # Run slicer and DFM analysis concurrently — they're independent calls to
    # separate services, no reason to make one wait on the other.
    (analysis_result, analysis_error), (dfm_result, dfm_error) = await asyncio.gather(
        analyze_slicer(filename, content, content_type),
        analyze_dfm(filename, content, content_type, ext),
    )

    if analysis_error:
        logger.error(f"Failed to analyze {file.filename}: {analysis_error}")
    if dfm_error:
        logger.error(f"DFM analysis failed for {file.filename}: {dfm_error}")

    # Best-effort audit-trail row — never blocks the upload response if it fails.
    uploaded_file_id = None
    geometry_hash = hashlib.sha256(content).hexdigest()
    try:
        geometry = (analysis_result or {}).get("geometry") if analysis_result else None
        bbox = (geometry or {}).get("boundingBox") or []
        import typing
        record = await db.uploadedfile.create(
            data=typing.cast(typing.Any, {
                "originalName": file.filename or unique_filename,
                "fileUrl": proxy_url,
                "fileSizeBytes": len(content),
                "fileType": ext,
                "geometryHash": geometry_hash,
                "volumeMm3": geometry.get("volumeMm3") if geometry else None,
                "surfaceAreaMm2": geometry.get("surfaceAreaMm2") if geometry else None,
                "boundingBoxX": bbox[0] if len(bbox) > 0 else None,
                "boundingBoxY": bbox[1] if len(bbox) > 1 else None,
                "boundingBoxZ": bbox[2] if len(bbox) > 2 else None,
                "triangleCount": geometry.get("triangleCount") if geometry else None,
                "isManifold": geometry.get("isManifold") if geometry else None,
                "analysisStatus": "ready" if geometry else ("error" if analysis_error else "pending"),
            })
        )
        uploaded_file_id = record.id
    except Exception as e:
        logger.error(f"Failed to persist UploadedFile record for {file.filename}: {str(e)}")

    return {
        "original_name": file.filename,
        "stored_name": unique_filename,
        "url": proxy_url,
        "size": len(content),
        "uploadedFileId": uploaded_file_id,
        "geometryHash": geometry_hash,
        "analysis": analysis_result,
        "analysisError": analysis_error,
        "dfm": dfm_result,
        "dfmError": dfm_error,
    }


@router.post("/upload")
async def upload_files(request: Request, files: List[UploadFile] = File(...)):
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {MAX_FILES_PER_UPLOAD} files allowed per upload."
        )

    # Process every uploaded file in this batch concurrently.
    try:
        results = await asyncio.gather(*(process_single_file(f, request) for f in files))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process uploads: {str(e)}"
        )

    return {
        "message": "Files uploaded successfully",
        "files": results
    }


@router.get("/{filename:path}")
async def get_file(filename: str):
    """Fetch a file using StorageService (Supabase storage or local disk fallback)."""
    # Same event-loop-blocking concern as store_file above -- offload the
    # synchronous supabase-py download call to the threadpool.
    content, err_msg, status_code = await run_in_threadpool(storage_service.get_file_content, filename)
    if err_msg or content is None:
        raise HTTPException(status_code=status_code, detail=err_msg or "File not found")

    from fastapi.responses import StreamingResponse
    import io

    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

