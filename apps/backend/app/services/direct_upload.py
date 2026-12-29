"""Direct-to-bucket uploads, up to 300 MB (Metorite 1569, phase 2a).

Cloud Run refuses HTTP/1 request bodies over 32 MiB, so a big model can't
come through the backend. Instead:

1. ``start``: the backend picks the object key (``quote/direct/<uuid>.stl``),
   opens a GCS resumable upload session for exactly the declared size, and
   returns the session URI plus a signed session token.
2. The browser PUTs the file to the session URI in chunks (resumable).
3. ``complete``: the backend checks the object (size, STL header) while
   streaming it once -- SHA-256 and bounding box in the same pass, never more
   than one chunk in memory -- then moves it to the content-addressed key
   today's uploads use (``quote/<sha256>.stl``) and writes the same
   UploadedFile row.

The session token binds the upload to whoever started it, without any
server-side state (the backend runs one instance, but a restart must not
orphan an upload in progress). It is an HMAC over the key, the owner, the
declared size and an expiry. A token started by a signed-in user only
completes for that user; a guest's token is a bearer capability, like the
session URI the guest already holds.
"""

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any, Optional

from app.api.core.upload_limits import MAX_DIRECT_UPLOAD_BYTES
from app.services.stl_bbox import NotAnStl, StlInspection, StlStreamInspector

SESSION_PREFIX = "quote/direct/"
STL_EXT = ".stl"
# The browser has this long to finish the upload and call complete. GCS keeps
# a resumable session open for a week, so the token is the tighter bound.
SESSION_TTL_SECONDS = 24 * 3600
# Read size when checking and hashing a stored upload: memory stays at about
# this much however big the file is.
READ_CHUNK_BYTES = 8 * 1024 * 1024
# What the stored object is served as, whatever the browser claims: a model
# file is never served as something a browser would render.
STORED_CONTENT_TYPE = "application/octet-stream"


class SessionTokenError(ValueError):
    """The session token is malformed, forged or expired."""


class DirectUploadError(Exception):
    """complete() refused the upload; ``status`` and ``detail`` go to the caller."""

    def __init__(self, status: int, detail: Any, delete_object: bool = False):
        super().__init__(str(detail))
        self.status = status
        self.detail = detail
        self.delete_object = delete_object


def _key() -> bytes:
    base = os.getenv("JWT_SECRET_KEY", "")
    if not base:
        raise RuntimeError("JWT_SECRET_KEY must be set to sign direct-upload sessions.")
    return hmac.new(base.encode(), b"fracktal-direct-upload-v1", hashlib.sha256).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def owner_of(user: Optional[dict]) -> str:
    """``<role>:<id>`` for a signed-in caller, ``guest`` otherwise."""
    if user and user.get("id"):
        return f"{user.get('role') or 'customer'}:{user['id']}"
    return "guest"


def new_session_key() -> str:
    """Server-chosen; nothing from the client goes into the key."""
    return f"{SESSION_PREFIX}{uuid.uuid4().hex}{STL_EXT}"


def is_session_key(key: str) -> bool:
    rest = key[len(SESSION_PREFIX):] if key.startswith(SESSION_PREFIX) else ""
    stem = rest[: -len(STL_EXT)] if rest.endswith(STL_EXT) else ""
    return len(stem) == 32 and all(c in "0123456789abcdef" for c in stem)


def mint_token(
    *,
    key: str,
    owner: str,
    size_bytes: int,
    file_name: str,
    sha256: Optional[str] = None,
    now: Optional[float] = None,
) -> tuple[str, int]:
    """(token, exp) for one upload session."""
    exp = int((now if now is not None else time.time()) + SESSION_TTL_SECONDS)
    payload = {"k": key, "o": owner, "s": size_bytes, "n": file_name, "h": sha256, "e": exp}
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    sig = _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}", exp


@dataclass(frozen=True)
class SessionClaims:
    key: str
    owner: str
    size_bytes: int
    file_name: str
    sha256: Optional[str]
    exp: int


def verify_token(token: str, now: Optional[float] = None) -> SessionClaims:
    try:
        body, sig = token.split(".", 1)
        expected = _b64(hmac.new(_key(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            raise SessionTokenError("bad signature")
        payload = json.loads(_unb64(body))
        claims = SessionClaims(
            key=str(payload["k"]),
            owner=str(payload["o"]),
            size_bytes=int(payload["s"]),
            file_name=str(payload["n"]),
            sha256=payload.get("h"),
            exp=int(payload["e"]),
        )
    except SessionTokenError:
        raise
    except Exception as e:
        raise SessionTokenError("malformed token") from e
    if claims.exp < (now if now is not None else time.time()):
        raise SessionTokenError("expired")
    if not is_session_key(claims.key):
        raise SessionTokenError("not a session key")
    return claims


def check_owner(claims: SessionClaims, user: Optional[dict]) -> bool:
    """A signed-in user's session completes only for that user. A guest's
    session completes for whoever holds its token."""
    if claims.owner == "guest":
        return True
    return claims.owner == owner_of(user)


def inspect_stored_upload(storage: Any, key: str, declared_size: int, chunk_size: int = READ_CHUNK_BYTES) -> StlInspection:
    """Check a finished direct upload where it is stored, streaming it once.

    Raises DirectUploadError: 404 if the object isn't there (the upload never
    finished), 400 on a size mismatch or a non-STL, 413 over the cap. Every
    refusal but the 404 asks the caller to delete the object.
    """
    size = storage.object_size(key)
    if size is None:
        raise DirectUploadError(404, "The upload didn't finish. Upload the file again.")
    if size > MAX_DIRECT_UPLOAD_BYTES:
        raise DirectUploadError(413, "File is larger than 300 MB.", delete_object=True)
    if size != declared_size:
        raise DirectUploadError(
            400, "The uploaded file is not the size that was declared. Upload it again.", delete_object=True
        )
    inspector = StlStreamInspector(size)
    try:
        for chunk in storage.iter_chunks(key, chunk_size):
            inspector.feed(chunk)
        result = inspector.finish()
    except NotAnStl:
        raise DirectUploadError(
            400,
            "This file couldn't be read as an STL. Check that it's a valid STL and upload it again.",
            delete_object=True,
        )
    if result.size_bytes != size:
        raise DirectUploadError(
            400, "The uploaded file is not the size that was declared. Upload it again.", delete_object=True
        )
    return result
