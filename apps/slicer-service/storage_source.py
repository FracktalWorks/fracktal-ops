"""Read an uploaded model straight from the uploads bucket (Metorite 1588).

Cloud Run refuses an HTTP/1 request body over 32 MiB, so the backend can't
send a 31-50 MB file to /analyze as bytes. With the backend's
ENGINES_READ_FROM_STORAGE on, it sends the file's storage key instead
(``storageKey`` form field) and this module streams the object from
``GCS_BUCKET`` to a temp file: never the whole object in memory.

Only the backend's content-addressed model keys are readable:
``quote/<64 lowercase hex>.stl`` and ``order/<64 lowercase hex>.stl``
(apps/backend/app/services/storage_service.py ``content_key`` lowercases the
extension). Nothing else in the bucket: no other prefix, no ``..``, no
arbitrary object. The service is private (Cloud Run IAM, only the backend's
service account may call it), and its service account needs only
``roles/storage.objectViewer`` on the bucket.

DFM-Engine has its own copy of this module (separate repo, deployed on its
own); keep the two in step by hand.
"""

import hashlib
import os
import re
from typing import Any, BinaryIO, Optional

# The exact keys the backend stores models under, and nothing else.
_ENGINE_KEY = re.compile(r"\A(?:quote|order)/[0-9a-f]{64}\.stl\Z")

READ_CHUNK_BYTES = 8 * 1024 * 1024


class StorageKeyInvalid(ValueError):
    """The key is not one of the backend's model keys."""


class StorageObjectMissing(LookupError):
    """No object under that key."""


class StorageObjectTooLarge(Exception):
    def __init__(self, size_bytes: int):
        super().__init__(f"Stored object is {size_bytes} bytes.")
        self.size_bytes = size_bytes


class StorageUnavailable(RuntimeError):
    """Storage is not configured here, or a read failed (outage, permission)."""


def is_valid_storage_key(key: Optional[str]) -> bool:
    return isinstance(key, str) and bool(_ENGINE_KEY.match(key))


# Tests replace this with a fake; the real client needs Application Default
# Credentials, so it is never built at import time.
_client: Any = None


def _bucket():
    global _client
    name = (os.environ.get("GCS_BUCKET") or "").strip()
    if not name:
        raise StorageUnavailable("GCS_BUCKET is not set on this service.")
    if _client is None:
        from google.cloud import storage  # type: ignore

        _client = storage.Client()
    return _client.bucket(name)


def _is_not_found(exc: BaseException) -> bool:
    return getattr(exc, "code", None) == 404


def fetch_to_file(key: str, dest: BinaryIO, max_bytes: int, chunk_size: int = READ_CHUNK_BYTES) -> tuple[int, str]:
    """Stream the object ``key`` into ``dest``; return (size, sha256 hex).

    The object's size is checked against ``max_bytes`` before any byte is
    read, and the running count is checked again while reading (the size
    could change between the two only if the object were rewritten).
    """
    if not is_valid_storage_key(key):
        raise StorageKeyInvalid(key)
    try:
        blob = _bucket().get_blob(key)
    except StorageUnavailable:
        raise
    except Exception as exc:
        raise _storage_error(key, exc) from exc
    if blob is None:
        raise StorageObjectMissing(key)
    declared = int(blob.size or 0)
    if declared > max_bytes:
        raise StorageObjectTooLarge(declared)

    try:
        # BlobReader: ranged GETs of chunk_size each, never the whole object.
        reader = blob.open("rb", chunk_size=chunk_size)
    except Exception as exc:
        raise _storage_error(key, exc) from exc

    hasher = hashlib.sha256()
    size = 0
    with reader:
        while True:
            try:
                chunk = reader.read(chunk_size)
            except Exception as exc:
                raise _storage_error(key, exc) from exc
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise StorageObjectTooLarge(size)
            hasher.update(chunk)
            # A failed write (disk full) is this service's own fault, not
            # storage's: it propagates as itself.
            dest.write(chunk)
    return size, hasher.hexdigest()


def _storage_error(key: str, exc: BaseException) -> Exception:
    if _is_not_found(exc):
        return StorageObjectMissing(key)
    return StorageUnavailable(f"Could not read {key}: {exc!r}")
