"""Direct-to-bucket uploads up to 300 MB, behind DIRECT_UPLOAD_ENABLED.

Mounted at /api/upload. See services/direct_upload.py for the flow and
docs/operations/DIRECT-UPLOADS.md for the bucket settings a person makes
before the flag goes on.

    GET  /api/upload/config                  flag + limits for the frontend
    POST /api/upload/direct/start            open a resumable session
    POST /api/upload/direct/complete         check, hash, store, audit row
    PUT  /api/upload/direct/local/{token}    dev/test stand-in for the GCS
                                             session URI (STORAGE_BACKEND=local)

With the flag off, every /direct route is a 404 and /api/files/upload is
untouched.
"""

import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.api.core.db import db
from app.api.core.rate_limit import ComputeRateLimit
from app.api.core.upload_limits import (
    FORWARD_MAX_BYTES,
    MAX_DIRECT_UPLOAD_BYTES,
    auto_price_limit,
    direct_upload_enabled,
    engines_read_from_storage,
    too_large_to_auto_price,
)
from app.api.routes.auth import get_current_user_optional
from app.api.routes.upload import persist_uploaded_file_metadata
from app.services import direct_upload as du
from app.services.storage_service import storage_service

router = APIRouter()
logger = logging.getLogger("uvicorn")

# What a browser sends per PUT to the local stand-in (the client uses 8 MiB).
_LOCAL_MAX_CHUNK_BYTES = 16 * 1024 * 1024
_CONTENT_RANGE = re.compile(r"^bytes (?:(\d+)-(\d+)|\*)/(\d+)$")


def _require_enabled() -> None:
    if not direct_upload_enabled():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


def _engines_read_by_key() -> bool:
    """Whether the slicer and DFM read stored files themselves: the flag, and
    a bucket they can read (services/quote_calculation.py decides per file
    the same way)."""
    if not engines_read_from_storage():
        return False
    try:
        return storage_service.provider_name == "gcs"
    except Exception:
        return False


def _auto_price_limit() -> int:
    return auto_price_limit(engines_read_by_key=_engines_read_by_key())


def _origin_allowed(origin: str) -> bool:
    """The same origins main.py's CORS middleware lets call this API."""
    exact = [o.strip() for o in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if o.strip()] or [
        "http://localhost:8080"
    ]
    if origin in exact:
        return True
    pattern = os.getenv("CORS_ALLOWED_ORIGIN_REGEX")
    return bool(pattern and re.fullmatch(pattern, origin))


# ── Models ──────────────────────────────────────────────────────────────────


class UploadConfigResponse(BaseModel):
    directUploadEnabled: bool
    maxDirectUploadBytes: int
    # The most the backend sends the slicer or DFM as bytes in one request.
    forwardMaxBytes: int
    # A file this size or bigger isn't sliced or DFM-checked: our team prices
    # it. AUTO_PRICE_MAX_BYTES (50 MB) when the engines read stored files
    # themselves, else no more than forwardMaxBytes + 1 (Metorite 1588).
    autoPriceMaxBytes: int
    chunkSizeBytes: int


class DirectUploadStartRequest(BaseModel):
    fileName: str = Field(..., min_length=1, max_length=255)
    sizeBytes: int = Field(..., ge=1)
    sha256: Optional[str] = Field(None, pattern=r"^[0-9a-fA-F]{64}$")
    # Accepted for the record only: the object is always stored as
    # application/octet-stream.
    contentType: Optional[str] = Field(None, max_length=255)


class DirectUploadStartResponse(BaseModel):
    uploadUrl: str
    objectKey: str
    expiresAt: str
    sessionToken: str
    chunkSizeBytes: int
    provider: str


class DirectUploadCompleteRequest(BaseModel):
    objectKey: str = Field(..., max_length=255)
    sessionToken: str = Field(..., max_length=4096)


class UploadedFileResult(BaseModel):
    # The same keys /api/files/upload returns per file...
    original_name: str
    stored_name: str
    url: str
    size: int
    uploadedFileId: Optional[str] = None
    geometryHash: str
    dfm: Optional[Any] = None
    dfmError: Optional[str] = None
    # ...plus what a large file's card shows instead of a 3D preview.
    boundingBoxMm: Optional[list[float]] = None
    triangleCount: Optional[int] = None
    largeFile: bool = False


class DirectUploadCompleteResponse(BaseModel):
    message: str
    files: list[UploadedFileResult]


# ── Routes ──────────────────────────────────────────────────────────────────


@router.get("/config", response_model=UploadConfigResponse)
async def upload_config() -> dict:
    return {
        "directUploadEnabled": direct_upload_enabled(),
        "maxDirectUploadBytes": MAX_DIRECT_UPLOAD_BYTES,
        "forwardMaxBytes": FORWARD_MAX_BYTES,
        "autoPriceMaxBytes": _auto_price_limit(),
        "chunkSizeBytes": du.READ_CHUNK_BYTES,
    }


@router.post(
    "/direct/start",
    response_model=DirectUploadStartResponse,
    dependencies=[Depends(_require_enabled), Depends(ComputeRateLimit("direct_upload", 20))],
)
async def start_direct_upload(request: Request, body: DirectUploadStartRequest) -> dict:
    # Same caller rules as /api/files/upload: guests may upload (they log in
    # to order, not to get a price).
    if not body.fileName.lower().endswith(du.STL_EXT):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Only STL files can be uploaded this way.")
    if body.sizeBytes > MAX_DIRECT_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File is larger than 300 MB.")
    origin = request.headers.get("origin")
    if origin and not _origin_allowed(origin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Uploads from this site aren't allowed.")

    user = await get_current_user_optional(request)
    key = du.new_session_key()
    token, exp = du.mint_token(
        key=key,
        owner=du.owner_of(user),
        size_bytes=body.sizeBytes,
        file_name=body.fileName,
        sha256=body.sha256.lower() if body.sha256 else None,
    )
    try:
        session_url = await run_in_threadpool(
            storage_service.create_direct_upload_session, key, body.sizeBytes, du.STORED_CONTENT_TYPE, origin
        )
        provider = storage_service.provider_name
    except Exception as e:
        logger.error(f"Could not open a direct upload session for {key}: {e}", exc_info=True)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not start the upload. Please try again.")
    upload_url = session_url or str(request.url_for("direct_upload_local_put", token=token))
    return {
        "uploadUrl": upload_url,
        "objectKey": key,
        "expiresAt": datetime.fromtimestamp(exp, tz=timezone.utc).isoformat(),
        "sessionToken": token,
        "chunkSizeBytes": du.READ_CHUNK_BYTES,
        "provider": provider,
    }


@router.post(
    "/direct/complete",
    response_model=DirectUploadCompleteResponse,
    dependencies=[Depends(_require_enabled), Depends(ComputeRateLimit("direct_upload_complete", 20))],
)
async def complete_direct_upload(request: Request, body: DirectUploadCompleteRequest) -> dict:
    try:
        claims = du.verify_token(body.sessionToken)
    except du.SessionTokenError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This upload session isn't valid any more. Upload the file again.")
    if claims.key != body.objectKey:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This upload session isn't valid for that file.")
    user = await get_current_user_optional(request)
    if not du.check_owner(claims, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This upload was started by another account.")

    key = claims.key
    try:
        inspection = await run_in_threadpool(du.inspect_stored_upload, storage_service, key, claims.size_bytes)
    except du.DirectUploadError as e:
        if e.delete_object:
            await run_in_threadpool(storage_service.delete, key)
        raise HTTPException(e.status, e.detail)
    except Exception as e:
        logger.error(f"Could not read direct upload {key}: {e}", exc_info=True)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not read the uploaded file. Please try again.")

    if claims.sha256 and claims.sha256 != inspection.sha256:
        await run_in_threadpool(storage_service.delete, key)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file doesn't match its checksum. Upload it again.")

    try:
        stored_key = await run_in_threadpool(
            storage_service.adopt_direct_upload, key, inspection.sha256, du.STL_EXT
        )
    except Exception as e:
        logger.error(f"Could not store direct upload {key}: {e}", exc_info=True)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not store the uploaded file. Please try again.")

    proxy_url = str(request.url_for("get_file", filename=stored_key))
    uploaded_file_id = await persist_uploaded_file_metadata(
        db,
        original_name=claims.file_name,
        file_url=proxy_url,
        file_size_bytes=inspection.size_bytes,
        file_type=du.STL_EXT,
        geometry_hash=inspection.sha256,
        stored_key=stored_key,
        # Pricing reads these instead of downloading the file (Metorite 1588).
        bounding_box=inspection.bbox,
        triangle_count=inspection.triangle_count,
    )
    return {
        "message": "Files uploaded successfully",
        "files": [
            {
                "original_name": claims.file_name,
                "stored_name": stored_key,
                "url": proxy_url,
                "size": inspection.size_bytes,
                "uploadedFileId": uploaded_file_id,
                "geometryHash": inspection.sha256,
                "dfm": None,
                "dfmError": None,
                "boundingBoxMm": inspection.bbox,
                "triangleCount": inspection.triangle_count,
                "largeFile": too_large_to_auto_price(inspection.size_bytes, _auto_price_limit()),
            }
        ],
    }


@router.put("/direct/local/{token}", name="direct_upload_local_put", dependencies=[Depends(_require_enabled)])
async def local_chunk_put(token: str, request: Request) -> Response:
    """The GCS resumable-upload protocol, as much of it as the browser uses:
    ``Content-Range: bytes a-b/total`` appends a chunk, ``bytes */total`` asks
    for the offset. 308 + ``Range: bytes=0-n`` while incomplete, 200 at the end.
    Only with STORAGE_BACKEND=local; the token is the capability, like a GCS
    session URI."""
    if storage_service.provider_name != "local":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    try:
        claims = du.verify_token(token)
    except du.SessionTokenError:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This upload session isn't valid any more.")
    match = _CONTENT_RANGE.match(request.headers.get("content-range", "").strip())
    if not match or int(match.group(3)) != claims.size_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Content-Range must be 'bytes a-b/<declared size>'.")

    def _incomplete(offset: int) -> Response:
        headers = {"Range": f"bytes=0-{offset - 1}"} if offset > 0 else {}
        return Response(status_code=308, headers=headers)

    if match.group(1) is None:
        offset = await run_in_threadpool(storage_service.local_upload_offset, claims.key)
        if offset >= claims.size_bytes:
            return Response(status_code=200, content=b"{}", media_type="application/json")
        return _incomplete(offset)

    start, end = int(match.group(1)), int(match.group(2))
    data = await request.body()
    if end < start or len(data) != end - start + 1 or len(data) > _LOCAL_MAX_CHUNK_BYTES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The chunk doesn't match its Content-Range.")
    current = await run_in_threadpool(storage_service.local_upload_offset, claims.key)
    if start != current:
        return _incomplete(current)  # the client resumes from the real offset
    try:
        offset = await run_in_threadpool(
            storage_service.local_write_chunk, claims.key, start, data, claims.size_bytes
        )
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The chunk doesn't match its Content-Range.")
    if offset >= claims.size_bytes:
        return Response(status_code=200, content=b"{}", media_type="application/json")
    return _incomplete(offset)
