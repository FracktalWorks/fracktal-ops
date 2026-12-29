import os

from fastapi import HTTPException, UploadFile

_CHUNK_BYTES = 1024 * 1024


async def read_upload_capped(file: UploadFile, max_bytes: int, too_large_detail: str, content_length: str | None = None) -> bytes:
    """Read an upload in 1 MB chunks, failing with 413 as soon as it passes
    max_bytes -- the whole body is never held in memory past the cap.

    Accumulates into a bytearray: `content += chunk` on bytes copies the
    whole buffer each time (quadratic, ~1.25 GB of copying for a 50 MB file).
    """
    if content_length and content_length.isdigit() and int(content_length) > max_bytes:
        raise HTTPException(status_code=413, detail=too_large_detail)

    buf = bytearray()
    while chunk := await file.read(_CHUNK_BYTES):
        buf += chunk
        if len(buf) > max_bytes:
            raise HTTPException(status_code=413, detail=too_large_detail)
    return bytes(buf)


# ── Direct-to-bucket uploads (Metorite 1569, phase 2a) ─────────────────────
# Cloud Run refuses HTTP/1 request bodies over 32 MiB, so anything bigger
# can't come through the backend: the browser uploads it straight to the
# bucket (routes/direct_upload.py). Off unless DIRECT_UPLOAD_ENABLED=true.
# Decimal, like every other cap in this app.
MAX_DIRECT_UPLOAD_BYTES = 300 * 1000 * 1000

# The biggest file the backend still forwards as bytes to slicer-service and
# DFM-Engine (both Cloud Run over HTTP/1, so the same 32 MiB request cap,
# less multipart overhead). Above it a part is priced by our team.
FORWARD_MAX_BYTES = 30 * 1000 * 1000

# Today's single-request upload cap (upload.py's MAX_FILE_SIZE). Repeated
# here, not imported, so this module stays import-cycle free.
LEGACY_UPLOAD_MAX_BYTES = 50 * 1000 * 1000

LARGE_FILE_CODE = "LARGE_FILE"
LARGE_FILE_MESSAGE = "Large file: priced by our team"


def direct_upload_enabled() -> bool:
    """Read at call time so a test (or an env change on a new revision) applies."""
    return os.getenv("DIRECT_UPLOAD_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def too_large_to_forward(size_bytes: int | None) -> bool:
    """True when a stored file must not be sent as bytes to slicer/DFM.

    With the flag on: anything over FORWARD_MAX_BYTES. With it off, only a
    file over today's upload cap -- which only a direct upload (made while
    the flag was on) can produce -- so behaviour with the flag off is
    exactly what it was before direct uploads existed.
    """
    if not isinstance(size_bytes, int) or size_bytes <= 0:
        return False
    limit = FORWARD_MAX_BYTES if direct_upload_enabled() else LEGACY_UPLOAD_MAX_BYTES
    return size_bytes > limit


def large_file_detail(size_bytes: int | None) -> dict:
    """The 422 detail for a part that goes to manual review for its size."""
    return {
        "code": LARGE_FILE_CODE,
        "message": LARGE_FILE_MESSAGE,
        "sizeBytes": size_bytes,
        "limitBytes": FORWARD_MAX_BYTES,
        "requiresManualReview": True,
    }
