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

# The biggest stored file the backend still sends as bytes to slicer-service
# or DFM-Engine. Both are Cloud Run over HTTP/1, which refuses a request body
# over 32 MiB (33,554,432 bytes), so one multipart request can carry at most
# that, less its framing (boundaries, part headers, the small form fields):
# 31 MiB, leaving 1 MiB for it.
#
# Not MAX_UPLOAD_BYTES: that is what the backend accepts in one upload
# request today (30 MB, #696). Files between 30 MB and about 32 MiB were
# stored before #696, when the only cap was Cloud Run's, and main still
# slices them; this limit keeps doing so.
FORWARD_MAX_BYTES = 31 * 1024 * 1024  # 32,505,856

# ── Automatic pricing up to 50 MB (Metorite 1588) ──────────────────────────
# A part whose file is AUTO_PRICE_MAX_BYTES or more is not sliced and not
# DFM-checked: it goes to staff, who price it by hand. Below it, every price
# is a real slice plus a DFM check. Decimal, env-configurable, default 50 MB
# (measured on 2 CPU / 4 GiB: a clean 50 MB, 1M-triangle mesh slices in 43 s
# and DFM takes 34 s).
AUTO_PRICE_MAX_BYTES_DEFAULT = 50_000_000

LARGE_FILE_CODE = "LARGE_FILE"
# Keep in step with LARGE_FILE_MESSAGE in apps/frontend/src/lib/uploadLimits.ts
# (test_upload_limits.py compares them).
LARGE_FILE_MESSAGE = "This file is large, so our team will price it and get back to you shortly."


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def direct_upload_enabled() -> bool:
    """Read at call time so a test (or an env change on a new revision) applies."""
    return _env_flag("DIRECT_UPLOAD_ENABLED")


def engines_read_from_storage() -> bool:
    """ENGINES_READ_FROM_STORAGE: send the slicer and DFM the file's storage
    key instead of its bytes, so files over FORWARD_MAX_BYTES can be priced
    automatically. Takes effect only with STORAGE_BACKEND=gcs (the engines
    read the bucket; they can't read the backend's local disk). Off: exactly
    main's behaviour, bytes and the 31 MiB cut-off."""
    return _env_flag("ENGINES_READ_FROM_STORAGE")


def auto_price_max_bytes() -> int:
    """AUTO_PRICE_MAX_BYTES, or the 50 MB default when unset or not a
    positive whole number. Read at call time."""
    raw = os.getenv("AUTO_PRICE_MAX_BYTES", "").strip()
    try:
        value = int(raw)
    except ValueError:
        return AUTO_PRICE_MAX_BYTES_DEFAULT
    return value if value > 0 else AUTO_PRICE_MAX_BYTES_DEFAULT


def auto_price_limit(engines_read_by_key: bool) -> int:
    """The smallest file size that is NOT priced automatically.

    With the engines reading the file by its storage key, that is
    AUTO_PRICE_MAX_BYTES. Sending bytes, it is also capped by what one
    request to slicer-service/DFM can carry: anything over FORWARD_MAX_BYTES
    would be refused by Cloud Run before either saw it.
    """
    limit = auto_price_max_bytes()
    if engines_read_by_key:
        return limit
    return min(limit, FORWARD_MAX_BYTES + 1)


def too_large_to_auto_price(size_bytes: int | None, limit: int) -> bool:
    """True when a stored file of size_bytes goes to staff instead of the
    slicer and DFM. An unknown size is never "too large" (main did the same)."""
    if not isinstance(size_bytes, int) or isinstance(size_bytes, bool) or size_bytes <= 0:
        return False
    return size_bytes >= limit


def too_large_to_forward(size_bytes: int | None) -> bool:
    """True when a stored file must not be sent as bytes to slicer/DFM:
    over FORWARD_MAX_BYTES (31 MiB), whatever any flag says. Such a request
    would be refused by Cloud Run before the engine saw it."""
    return too_large_to_auto_price(size_bytes, FORWARD_MAX_BYTES + 1)


def large_file_detail(size_bytes: int | None, limit_bytes: int = FORWARD_MAX_BYTES + 1) -> dict:
    """The 422 detail for a part that goes to manual review for its size.
    limit_bytes: the smallest size not priced automatically."""
    if limit_bytes == FORWARD_MAX_BYTES + 1:
        reason = (
            "The file is larger than 31 MiB, the most the slicer and the "
            "printability check can take in one request, so our team prices it."
        )
    else:
        reason = (
            f"Files of {_format_mb(limit_bytes / 1_000_000)} MB and over are priced by our team, "
            "not by the automatic slice and printability check."
        )
    return {
        "code": LARGE_FILE_CODE,
        "message": LARGE_FILE_MESSAGE,
        "sizeBytes": size_bytes,
        "limitBytes": limit_bytes,
        "reason": reason,
        "requiresManualReview": True,
    }
