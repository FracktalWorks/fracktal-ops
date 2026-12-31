import os
from pathlib import Path
import hashlib
import logging
import asyncio
import typing
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, UploadFile, File, HTTPException, status, Request, Depends
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool
from app.api.core.db import db
from app.api.core.request_context import outbound_request_id_header
from app.api.core.rate_limit import ComputeRateLimit
from app.api.core.upload_limits import read_upload_capped, MAX_UPLOAD_BYTES, FILE_TOO_LARGE_MESSAGE, MAX_FILES_PER_UPLOAD, FORWARD_MAX_BYTES

from app.services.storage_service import storage_service
from app.services import file_links
from app.api.routes.auth import get_current_user_optional
from app.api.core.errors import server_error

router = APIRouter()
logger = logging.getLogger("uvicorn")

# Global lock serializing synchronous storage uploads (see process_single_file).
UPLOAD_STORAGE_LOCK = asyncio.Lock()

ALLOWED_EXTENSIONS = {".stl", ".step", ".stp", ".3mf", ".obj", ".iges", ".igs"}
# Per file, and in practice per request: Cloud Run refuses a request body
# over 32 MiB before this code runs, so the limit sits just under it. The
# numbers and the staging check are in app/api/core/upload_limits.py; the
# direct-to-storage upload that lifts it to 300 MB is Metorite 1569. Was
# 50 MB until 2026-12-29, which Cloud Run never let through (a 40 MB file got
# Google's own 413); before that 100 MB until 2026-08-12, which the old
# Supabase bucket never let through. Same failure both times: a limit no
# request could reach, and an error the app could not explain.
MAX_FILE_SIZE = MAX_UPLOAD_BYTES
# Chunk size when a big stored file is streamed back (get_file).
STREAM_CHUNK_BYTES = 8 * 1024 * 1024

# NOTE: analyze_slicer() was removed 2026-09-10 (single-slice architecture).
# The upload endpoint no longer calls the slicer-service. Geometry extraction
# happens once, at /pricing/calculate time, with the customer's real config.
# The old function called slicer-service with hardcoded defaults (julia_250,
# PLA, 20% infill, 0.2mm) — producing geometry that was immediately stale the
# moment the customer selected a different material, and added a full CuraEngine
# slice per file regardless of whether the customer ever clicked Calculate.


async def persist_uploaded_file_metadata(
    db_client: typing.Any,
    *,
    original_name: str,
    file_url: str,
    file_size_bytes: int,
    file_type: str,
    geometry_hash: str,
    stored_key: typing.Optional[str] = None,
    bounding_box: typing.Optional[typing.Sequence[float]] = None,
    triangle_count: typing.Optional[int] = None,
) -> typing.Optional[str]:
    """
    Safely get or create an UploadedFile database record for an uploaded file.

    Deduplication and Isolation Rules (Issue #344):
    1. Canonical physical storage identity (fileUrl / stored_key) + exact originalName:
       Reuses an existing UploadedFile row only if BOTH the physical storage identity and
       the originalName match. This avoids creating duplicate database rows when a customer
       re-uploads or re-configures the same file with the same filename.
    2. NEVER reuse rows by geometryHash alone:
       Multiple customers uploading identical bytes under different filenames (e.g.
       Customer A's 'bracket.stl' vs Customer B's 'secret.stl') must each retain their own
       UploadedFile row so that quote and order snapshots preserve correct originalName
       and maintain strict filename isolation.
    3. Legacy flat keys are not merged:
       Matching on physical storage identity ensures legacy flat UUID keys (<uuid>.stl)
       are never merged with content-addressed keys (quote/<sha>.stl) merely because
       their geometryHash matches.
    4. Fail-safe / best-effort:
       Database lookup/insert failures are logged and caught, returning None without
       failing the upload HTTP request.

    bounding_box / triangle_count: what a streaming read of the stored file
    found (direct uploads, Metorite 1588). Kept on the row so pricing never
    has to download a large file to choose a machine or pre-check DFM.
    """
    geometry: dict = {}
    if bounding_box is not None and len(bounding_box) == 3:
        geometry.update(
            boundingBoxX=float(bounding_box[0]),
            boundingBoxY=float(bounding_box[1]),
            boundingBoxZ=float(bounding_box[2]),
        )
    if isinstance(triangle_count, int) and triangle_count > 0:
        geometry["triangleCount"] = triangle_count
    try:
        # Step 1: Check for existing metadata row matching physical URL and originalName
        existing = await db_client.uploadedfile.find_first(
            where={
                "fileUrl": file_url,
                "originalName": original_name,
            },
            order={"uploadedAt": "desc"},
        )
        if not existing and stored_key:
            # Fallback check by stored_key suffix in fileUrl (host/port agnostic)
            existing = await db_client.uploadedfile.find_first(
                where={
                    "fileUrl": {"endswith": stored_key},
                    "originalName": original_name,
                },
                order={"uploadedAt": "desc"},
            )

        if existing:
            # A reuse is a new upload as far as retention is concerned: the
            # cleanup job (retention_service) ages files by uploadedAt, so an
            # old row reused today must not look 40 days old and get its file
            # deleted while the customer is still configuring it.
            await db_client.uploadedfile.update(
                where={"id": existing.id},
                # Same stored bytes (same fileUrl), so the same geometry.
                data={"uploadedAt": datetime.now(timezone.utc), "retentionCheckedAt": None, **geometry},
            )
            logger.info(
                f"Reusing existing UploadedFile {existing.id} for '{original_name}' (fileUrl: {existing.fileUrl})"
            )
            return existing.id

        # Step 2: Create new record
        record = await db_client.uploadedfile.create(
            data=typing.cast(typing.Any, {
                "originalName": original_name,
                "fileUrl": file_url,
                "fileSizeBytes": file_size_bytes,
                "fileType": file_type,
                "geometryHash": geometry_hash,
                # The rest of the geometry is filled in at /pricing/calculate
                # time; a direct upload's box and triangle count come from
                # its streaming check.
                "volumeMm3": None,
                "surfaceAreaMm2": None,
                "boundingBoxX": None,
                "boundingBoxY": None,
                "boundingBoxZ": None,
                "triangleCount": None,
                "isManifold": None,
                "analysisStatus": "pending",
                **geometry,
            })
        )
        return record.id
    except Exception as e:
        logger.error(f"Failed to persist/lookup UploadedFile record for '{original_name}': {e}")
        # Concurrency safety: if create failed due to a race, attempt find_first once more
        try:
            retry = await db_client.uploadedfile.find_first(
                where={
                    "fileUrl": file_url,
                    "originalName": original_name,
                },
                order={"uploadedAt": "desc"},
            )
            if retry:
                return retry.id
        except Exception:
            pass
        return None


async def process_single_file(file: UploadFile, request: Request) -> dict:
    ext = os.path.splitext(file.filename)[1].lower() if file.filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{ext}' not allowed. Allowed extensions: {', '.join(ALLOWED_EXTENSIONS)}"
        )



    # Check the per-file cap per file, not against the combined multipart
    # Content-Length header (multiple valid files or a single file near the
    # limit with multipart headers can push total Content-Length past
    # MAX_FILE_SIZE). Bound the total multipart payload separately so an
    # oversized request is still rejected before buffering.
    content_length = request.headers.get("content-length")
    max_total_bytes = MAX_FILE_SIZE * 10
    if content_length:
        try:
            if int(content_length) > max_total_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"Total upload request exceeds the maximum allowed size ({max_total_bytes // 1_000_000} MB).",
                )
        except ValueError:
            pass
    content = await read_upload_capped(file, MAX_FILE_SIZE, FILE_TOO_LARGE_MESSAGE)

    content_type = file.content_type or "application/octet-stream"

    # Content-addressed + deduped: the object key is quote/<sha256><ext>, so
    # re-uploading identical bytes (measured 2026-09: 56 distinct files
    # uploaded 360 times) writes nothing new -- store_deduped just refreshes
    # the object's retention clock and hands back the same shared key.
    #
    # store_deduped is SYNCHRONOUS (network transfer of up to 30 MB) -- called
    # with no await/threadpool offload it blocks the whole single-process
    # event loop, so run_in_threadpool moves it to Starlette's worker pool.
    # The asyncio.Lock dates from the supabase-py client, which was not
    # thread-safe; it still serializes uploads one at a time per process.
    async with UPLOAD_STORAGE_LOCK:
        success, stored_key, err_msg = await run_in_threadpool(
            storage_service.store_deduped, content, ext, content_type
        )
    if not success or not stored_key:
        is_413 = bool(
            err_msg
            and (
                "413" in err_msg
                or "Payload too large" in err_msg
                or "maximum allowed size" in err_msg
                or "too large" in err_msg.lower()
            )
        )
        status_code = status.HTTP_413_CONTENT_TOO_LARGE if is_413 else status.HTTP_500_INTERNAL_SERVER_ERROR
        detail = FILE_TOO_LARGE_MESSAGE if is_413 else f"Failed to store file {file.filename}: {err_msg}"
        raise HTTPException(
            status_code=status_code,
            detail=detail,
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
    geometry_hash = hashlib.sha256(content).hexdigest()
    uploaded_file_id = await persist_uploaded_file_metadata(
        db,
        original_name=filename,
        file_url=proxy_url,
        file_size_bytes=len(content),
        file_type=ext,
        geometry_hash=geometry_hash,
        stored_key=stored_key,
    )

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
    except Exception:
        raise server_error(500, "Failed to process uploads")

    return {
        "message": "Files uploaded successfully",
        "files": results
    }


def _is_customer_file_key(key: str) -> bool:
    """A content-addressed model file (what the retention job deletes)."""
    from app.services.storage_service import ORDER_PREFIX, QUOTE_PREFIX, _BARE_CONTENT_NAME
    return key.startswith((QUOTE_PREFIX, ORDER_PREFIX)) or bool(_BARE_CONTENT_NAME.match(key))


DELETED_BY_RETENTION_CODE = "deleted_by_retention"


async def _deleted_file_detail() -> dict:
    """Why a record's file link no longer downloads: the retention job
    deleted it (the record keeps the link -- the foreign keys are SET NULL).
    Says how long files are kept, from the same settings the job reads --
    read-only, so this GET never seeds a settings row."""
    from app.services.app_setting_store import read_app_setting

    async def days(key: str, default: int) -> int:
        try:
            return int(await read_app_setting(key, str(default)))
        except ValueError:
            return default

    quote_days = await days("quote_retention_days", 35)
    delivered_days = await days("delivered_order_retention_days", 21)
    return {
        "code": DELETED_BY_RETENTION_CODE,
        "message": (
            f"This file was deleted under our retention policy: model files are kept {quote_days} days "
            f"after the last quote or a cancellation, and {delivered_days} days after delivery. "
            "Upload the file again to quote or order it."
        ),
    }


async def _missing_file_response(filename: str, err_msg: Optional[str]) -> HTTPException:
    """404 for a customer model file: the policy text only if the retention
    job recorded deleting it. Anything else is a file that should exist and
    doesn't -- an ERROR, so it alerts, never passed off as policy."""
    from app.services.retention_service import was_deleted_by_retention
    try:
        by_policy = await was_deleted_by_retention(filename)
    except Exception as e:
        logger.error(f"Could not check the retention record for {filename}: {e}")
        by_policy = False
    if by_policy:
        return HTTPException(status_code=404, detail=await _deleted_file_detail())
    logger.error(f"Customer model file {filename} is missing from storage and no retention deletion is recorded")
    return HTTPException(status_code=404, detail=err_msg or "File not found")
def _resolve_streamed(filename: str) -> Optional[tuple]:
    """(stored key, size) when the file is big enough to stream, else None.
    Any storage error -> None: the normal path below reports it as before."""
    try:
        found = storage_service.resolve_readable(filename)
    except Exception:
        return None
    if found and found[1] > FORWARD_MAX_BYTES:
        return found
    return None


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
    # A direct upload (up to 300 MB) is streamed from storage in chunks
    # rather than loaded whole -- whatever DIRECT_UPLOAD_ENABLED says now, so
    # turning the flag off (a rollback) never loads a stored 300 MB file into
    # this 1 GiB instance. Costs one metadata read per download; any error
    # in it falls through to the normal path, which reports it as before.
    large = await run_in_threadpool(_resolve_streamed, filename)
    if large is not None:
        stored_key, size = large
        from fastapi.responses import StreamingResponse

        return StreamingResponse(
            iterate_in_threadpool(storage_service.iter_chunks(stored_key, STREAM_CHUNK_BYTES)),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": file_links.content_disposition(name, filename.rsplit("/", 1)[-1]),
                "Content-Length": str(size),
            },
        )

    # Same event-loop-blocking concern as store_deduped above -- offload the
    # synchronous download call to the threadpool.
    content, err_msg, status_code = await run_in_threadpool(storage_service.get_file_content, filename)
    if err_msg or content is None:
        if (status_code or 500) >= 500:
            # A storage provider error: log it, don't send it (H2).
            logger.error(f"Could not read stored file {filename}: {err_msg}")
            raise HTTPException(status_code=status_code or 500, detail="Could not read the file. Please try again.")
        if status_code == 404 and _is_customer_file_key(filename):
            raise await _missing_file_response(filename, err_msg)
        raise HTTPException(status_code=status_code, detail=err_msg or "File not found")

    from fastapi.responses import StreamingResponse
    import io

    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/octet-stream",
        headers={"Content-Disposition": file_links.content_disposition(name, filename.rsplit('/', 1)[-1])}
    )

