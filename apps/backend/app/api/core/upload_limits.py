import os

from fastapi import HTTPException, UploadFile

_CHUNK_BYTES = 1024 * 1024

# The one upload limit for every route that takes a file (upload.py, dfm.py,
# slicer.py) and every message about it. 30 MB, decimal.
#
# Why 30 MB: the backend runs on Cloud Run over HTTP/1, which rejects a
# request body over 32 MiB (33,554,432 bytes) before the app sees it. Checked
# on staging 2026-12-29: a 31 MiB POST reached the app, a 33 MiB POST got a
# 413 from Google with no JSON body. The old 50 MB limit could never be
# reached, so a 40 MB file failed with an error the app could not explain.
# 30 MB leaves room under 32 MiB for the multipart framing around the file.
#
# Larger files (up to 300 MB) need direct upload to storage, which skips the
# request-body limit: Metorite 1569. Until that ships, this is the true limit.
#
# Keep in step with apps/frontend/src/lib/uploadLimits.ts (test_upload_limits.py
# reads that file and fails if the two differ). apps/slicer-service and
# apps/dfm have their own caps, above 32 MiB; they only get files from here.
MAX_UPLOAD_BYTES = 30_000_000
# Same arithmetic and formatting as the frontend's `${MAX_UPLOAD_BYTES / 1_000_000}`
# (a JS number prints as its shortest round-trip form, "30" or "30.5"; so does
# Python's repr, once a whole number drops its ".0"), so the two messages can't
# split if the limit stops being a whole number of MB.
MAX_UPLOAD_MB = MAX_UPLOAD_BYTES / 1_000_000


def _format_mb(mb: float) -> str:
    return str(int(mb)) if mb == int(mb) else repr(mb)


MAX_UPLOAD_MB_TEXT = _format_mb(MAX_UPLOAD_MB)

# Files in one PUT /api/files/upload. The frontend splits a bigger selection
# into requests of at most this many (and at most MAX_UPLOAD_BYTES).
MAX_FILES_PER_UPLOAD = 50

# The address customers are told to write to (owner's decision 2026-12-29:
# 3dprint@fracktal.in everywhere). The frontend's copy is CONTACT_EMAIL in
# apps/frontend/src/lib/contact.ts. Not the sender of system emails, which
# is configured in AppSetting (services/email_identity.py).
CONTACT_EMAIL = "3dprint@fracktal.in"

FILE_TOO_LARGE_MESSAGE = (
    f"This file is larger than {MAX_UPLOAD_MB_TEXT} MB, the current limit. "
    f"Larger uploads are coming soon. For now, reduce the file size or email us at {CONTACT_EMAIL}."
)

# Content-Length counts the whole multipart body: boundaries, part headers and
# small form fields as well as the file. Allowing this much on top of
# max_bytes keeps a file of exactly max_bytes from being refused by the
# header check; the chunked read below still holds the file to max_bytes.
MULTIPART_OVERHEAD_BYTES = 1_000_000


async def read_upload_capped(file: UploadFile, max_bytes: int, too_large_detail: str, content_length: str | None = None) -> bytes:
    """Read an upload in 1 MB chunks, failing with 413 as soon as it passes
    max_bytes -- the whole body is never held in memory past the cap.

    Accumulates into a bytearray: `content += chunk` on bytes copies the
    whole buffer each time (quadratic, ~465 MB of copying for a 30 MB file).
    """
    if (
        content_length
        and content_length.isdigit()
        and int(content_length) > max_bytes + MULTIPART_OVERHEAD_BYTES
    ):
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
# less multipart overhead). Above it a part is priced by our team. The one
# 30 MB limit above: the backend forwards no more than it can receive.
FORWARD_MAX_BYTES = MAX_UPLOAD_BYTES

LARGE_FILE_CODE = "LARGE_FILE"
LARGE_FILE_MESSAGE = "Large file: priced by our team"


def direct_upload_enabled() -> bool:
    """Read at call time so a test (or an env change on a new revision) applies."""
    return os.getenv("DIRECT_UPLOAD_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def too_large_to_forward(size_bytes: int | None) -> bool:
    """True when a stored file must not be sent as bytes to slicer/DFM.

    Anything over FORWARD_MAX_BYTES (= MAX_UPLOAD_BYTES, 30 MB), whatever
    the flag says: only a direct upload can be bigger, so with the flag off
    nothing a single-request upload can produce is affected, and after a
    rollback a stored large file still goes to manual review instead of
    being sent to a service that would refuse it.
    """
    if not isinstance(size_bytes, int) or size_bytes <= 0:
        return False
    return size_bytes > FORWARD_MAX_BYTES


def large_file_detail(size_bytes: int | None) -> dict:
    """The 422 detail for a part that goes to manual review for its size."""
    return {
        "code": LARGE_FILE_CODE,
        "message": LARGE_FILE_MESSAGE,
        "sizeBytes": size_bytes,
        "limitBytes": FORWARD_MAX_BYTES,
        "requiresManualReview": True,
    }
