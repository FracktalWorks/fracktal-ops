import os
from pathlib import Path
import hashlib
import logging
import asyncio
from typing import List, Optional
from fastapi import APIRouter, UploadFile, File, HTTPException, status, Request, Depends
from starlette.concurrency import run_in_threadpool
from app.api.core.db import db
from app.api.core.request_context import outbound_request_id_header
from app.api.core.rate_limit import ComputeRateLimit
from app.api.core.upload_limits import read_upload_capped

from app.services.storage_service import storage_service
from app.services import file_links
from app.api.routes.auth import get_current_user_optional

router = APIRouter()
logger = logging.getLogger("uvicorn")

# Global lock serializing synchronous storage uploads (see process_single_file).
UPLOAD_STORAGE_LOCK = asyncio.Lock()

ALLOWED_EXTENSIONS = {".stl", ".step", ".stp", ".3mf", ".obj", ".iges", ".igs"}
MAX_FILE_SIZE = 50 * 1000 * 1000  # 50MB (decimal; originally Supabase's bucket file_size_limit=50000000, kept as the product limit) — must match every other cap: dfm.py, apps/slicer-service, apps/dfm, and every frontend client-side cap. Was 100MB until 2026-08-12; that number was never actually deliverable — the Supabase storage bucket itself has always capped uploads well below it, so anything between 50-100MB passed every app-layer check and then 413'd invisibly at the one layer that actually enforced a limit.
MAX_FILES_PER_UPLOAD = 50

# NOTE: analyze_slicer() was removed 2026-09-10 (single-slice architecture).
# The upload endpoint no longer calls the slicer-service. Geometry extraction
# happens once, at /pricing/calculate time, with the customer's real config.
# The old function called slicer-service with hardcoded defaults (julia_250,
# PLA, 20% infill, 0.2mm) — producing geometry that was immediately stale the
# moment the customer selected a different material, and added a full CuraEngine
# slice per file regardless of whether the customer ever clicked Calculate.


async def process_single_file(file: UploadFile, request: Request) -> dict:
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{ext}' not allowed. Allowed extensions: {', '.join(ALLOWED_EXTENSIONS)}"
        )



    content = await read_upload_capped(file, MAX_FILE_SIZE, f"File {file.filename} exceeds the maximum size of {MAX_FILE_SIZE // (1024 * 1024)}MB.", request.headers.get("content-length"))

    content_type = file.content_type or "application/octet-stream"

    # Content-addressed + deduped: the object key is quote/<sha256><ext>, so
    # re-uploading identical bytes (measured 2026-09: 56 distinct files
    # uploaded 360 times) writes nothing new -- store_deduped just refreshes
    # the object's retention clock and hands back the same shared key. The
    # UploadedFile row below is still created per upload; only its fileUrl is
    # shared.
    #
    # store_deduped is SYNCHRONOUS (network transfer of up to 50MB) -- called
    # with no await/threadpool offload it blocks the whole single-process
    # event loop, so run_in_threadpool moves it to Starlette's worker pool.
    # The asyncio.Lock dates from the supabase-py client, which was not
    # thread-safe; it still serializes uploads one at a time per process.
    async with UPLOAD_STORAGE_LOCK:
        success, stored_key, err_msg = await run_in_threadpool(
            storage_service.store_deduped, content, ext, content_type
        )
    if not success or not stored_key:
        status_code = status.HTTP_413_PAYLOAD_TOO_LARGE if (err_msg and ("413" in err_msg or "Payload too large" in err_msg or "maximum allowed size" in err_msg)) else status.HTTP_500_INTERNAL_SERVER_ERROR
        raise HTTPException(
            status_code=status_code,
            detail=f"Failed to store file {file.filename}: {err_msg}"
        )
    unique_filename = stored_key

    # The key contains a slash (quote/<sha>.stl); get_file's {filename:path}
    # converter keeps it intact.
    proxy_url = str(request.url_for("get_file", filename=stored_key))

    # file.filename is Optional[str] per the UploadFile type — fall back to
    # the generated unique_filename (never None) so these calls don't pass
    # None through to code that assumes a real filename string.
    filename = file.filename or unique_filename

    # No DFM here (#326). Upload happens when the customer first clicks
    # Calculate, and /pricing/calculate runs the material-aware DFM check on
    # this same file moments later; an upload-time run had no material (so a
    # generic 2 mm / 45 deg verdict), was never stored, and nothing read it.

    # Best-effort audit-trail row — never blocks the upload response if it fails.
    # Geometry fields are intentionally null at upload time; they are populated
    # by /pricing/calculate on the first Calculate action.
    uploaded_file_id = None
    geometry_hash = hashlib.sha256(content).hexdigest()
    try:
        import typing
        record = await db.uploadedfile.create(
            data=typing.cast(typing.Any, {
                "originalName": file.filename or unique_filename,
                "fileUrl": proxy_url,
                "fileSizeBytes": len(content),
                "fileType": ext,
                "geometryHash": geometry_hash,
                # Geometry fields left null — populated at /pricing/calculate time.
                "volumeMm3": None,
                "surfaceAreaMm2": None,
                "boundingBoxX": None,
                "boundingBoxY": None,
                "boundingBoxZ": None,
                "triangleCount": None,
                "isManifold": None,
                "analysisStatus": "pending",
            })
        )
        uploaded_file_id = record.id
    except Exception as e:
        logger.error(f"Failed to persist/lookup UploadedFile record for {file.filename}: {str(e)}")

    return {
        "original_name": file.filename,
        "stored_name": unique_filename,
        "url": proxy_url,
        "size": len(content),
        "uploadedFileId": uploaded_file_id,
        "geometryHash": geometry_hash,
        # Kept (always null) so older frontend builds reading them still work.
        "dfm": None,
        "dfmError": None,
    }


@router.put("/upload", dependencies=[Depends(ComputeRateLimit("upload", 60))])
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
async def get_file(filename: str, request: Request, exp: Optional[str] = None, sig: Optional[str] = None,
                   name: Optional[str] = None):
    """Fetch a file using StorageService (GCS or local disk).

    Needs a signed link (``?exp=&sig=``, minted on every JSON response that
    carries the link -- services/file_links.py) or a staff session. A bare
    link copied out of an email, history or a log no longer downloads.

    ``name`` (optional) is the file name the download is saved as -- the
    customer's own name instead of the storage hash.
    """
    if file_links.REQUIRE_SIGNATURE and not file_links.verify(filename, exp, sig):
        user = await get_current_user_optional(request)
        if not user or user.get("role") not in ("internal", "admin"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This file link has expired or is not valid. Reload the page to get a fresh link.",
            )
    # Same event-loop-blocking concern as store_deduped above -- offload the
    # synchronous download call to the threadpool.
    content, err_msg, status_code = await run_in_threadpool(storage_service.get_file_content, filename)
    if err_msg or content is None:
        raise HTTPException(status_code=status_code, detail=err_msg or "File not found")

    from fastapi.responses import StreamingResponse
    import io

    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/octet-stream",
        headers={"Content-Disposition": file_links.content_disposition(name, filename.rsplit('/', 1)[-1])}
    )

