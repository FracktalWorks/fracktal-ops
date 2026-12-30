"""
Object storage for customer model files (STL/STEP/...).

Providers (selected by env ``STORAGE_BACKEND`` = local | gcs):

* ``local`` -- disk under ``uploads/`` (dev and tests; ephemeral on Cloud Run).
               Also what an unset STORAGE_BACKEND means.
* ``gcs``   -- Google Cloud Storage, bucket from ``GCS_BUCKET``, Application
               Default Credentials. Production.

Key layout (content-addressed, see ``store_deduped``):

    quote/<sha256hex><ext>   uploaded for a quote
    order/<sha256hex><ext>   copied here by ``promote_to_order`` when an order
                             is created (priced parts and review-only parts)
    quote/direct/<random>    a direct upload in progress (300 MB uploads),
                             moved to its quote/ key once complete

What gets deleted when is decided by the retention job
(``services/retention_service.py``: 35 days after the last quote/upload/
project activity or after a cancellation, 21 days after delivery, never
while an order is open). The bucket lifecycle (``scripts/gcs/lifecycle.json``)
is only a fail-safe behind it, for objects the job never reached: ``quote/``
at ``daysSinceCustomTime`` 90, ``order/`` at 365, ``quote/direct/`` at age 2
days (that last rule is still to be added by a person). The job touches
every file it keeps, so the fail-safe doesn't fire on a file in use.

Any other key (e.g. a flat ``<uuid>.stl`` written before content addressing)
is read as-is and never touched by the lifecycle rules.

Retention primitives (``touch`` / ``promote_to_order``) only do real work on
``gcs`` -- on ``local`` they are harmless no-ops.
"""

import hashlib
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional, Tuple

from app.api.core.config import settings

logger = logging.getLogger("uvicorn")

QUOTE_PREFIX = "quote/"
ORDER_PREFIX = "order/"

_FILE_URL_MARKER = "/api/files/"
# A bare content-addressed name, i.e. a quote/order key with its prefix cut off.
_BARE_CONTENT_NAME = re.compile(r"^[0-9a-f]{64}\.[a-z0-9]{1,10}$")
_EXT = re.compile(r"^\.[a-z0-9]{1,10}$")


class StorageConfigError(RuntimeError):
    """STORAGE_BACKEND names a provider that is not usable (missing config)."""


class StorageKeyError(ValueError):
    """A storage key failed the path-traversal guard."""


def is_safe_key(key: str) -> bool:
    """Path-traversal guard shared by every provider (S3-style keys may contain
    '/', but never '..', absolute paths, backslashes, empty segments or NULs)."""
    if not key or "\x00" in key or "\\" in key or key.startswith("/"):
        return False
    return all(seg not in ("", ".", "..") for seg in key.split("/"))


# The keys slicer-service and the DFM engine will read from the bucket
# themselves (storageKey on their /analyze, ENGINES_READ_FROM_STORAGE): a
# content-addressed STL, quote/ or order/, and nothing else. Both services
# validate the same pattern (their storage_source.py); keep the three in step.
_ENGINE_READABLE_KEY = re.compile(r"\A(?:quote|order)/[0-9a-f]{64}\.stl\Z")


def is_engine_readable_key(key: Optional[str]) -> bool:
    return isinstance(key, str) and bool(_ENGINE_READABLE_KEY.match(key))


def content_sha256_of_key(key: str) -> str:
    """The SHA-256 a content-addressed key is named after (``quote/<sha>.stl``):
    the content hash, checked when the file was stored (store_deduped hashes
    the bytes; adopt_direct_upload takes the streamed hash)."""
    if not is_engine_readable_key(key):
        raise ValueError(f"Not a content-addressed model key: {key!r}")
    return key.split("/", 1)[1][:64]


def key_from_file_url(file_url: str) -> str:
    """Storage key for a stored ``UploadedFile.fileUrl`` / ``folderPath``.

    fileUrl is the backend proxy URL (``https://host/api/files/<key>``) and the
    key may contain a slash (``quote/<sha>.stl``), so a bare ``split("/")[-1]``
    is wrong. Legacy flat URLs and URLs without the marker fall back to the
    last path segment, which is exactly what every caller did before.
    """
    if not file_url:
        return ""
    path = file_url.split("?", 1)[0].split("#", 1)[0]
    idx = path.find(_FILE_URL_MARKER)
    if idx != -1:
        return path[idx + len(_FILE_URL_MARKER):]
    return path.rsplit("/", 1)[-1]


def content_key(content: bytes, ext: str) -> str:
    """``quote/<sha256hex><ext>`` -- ext is lowercased and must look like ``.stl``."""
    ext = (ext or "").lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    if ext and not _EXT.match(ext):
        raise ValueError(f"Invalid file extension '{ext}'.")
    return f"{QUOTE_PREFIX}{hashlib.sha256(content).hexdigest()}{ext}"


def order_key_for(quote_key: str) -> str:
    return ORDER_PREFIX + quote_key[len(QUOTE_PREFIX):]


def _http_code(exc: BaseException) -> Optional[int]:
    """HTTP status of a google.api_core exception (``.code``), if any. Duck-typed
    so the provider needs no google import (and a fake client can raise the same)."""
    code = getattr(exc, "code", None)
    return code if isinstance(code, int) else None


# --------------------------------------------------------------------------
# Providers. put/get/exists raise on real errors; get returns None on "missing".
# --------------------------------------------------------------------------

class _LocalProvider:
    name = "local"
    label = "Failed to store file locally"
    supports_retention = False

    def __init__(self, upload_dir: Path):
        self.upload_dir = upload_dir

    def _path(self, key: str) -> Path:
        p = (self.upload_dir / key).resolve()
        if self.upload_dir not in p.parents:
            raise StorageKeyError(key)
        return p

    def put(self, key: str, content: bytes, content_type: str, overwrite: bool = True) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Atomic replace: a concurrent reader (or a concurrent identical upload)
        # never sees a half-written file.
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(content)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        logger.info(f"Successfully stored {key} to local storage at {path}")

    def get(self, key: str) -> Optional[bytes]:
        path = self._path(key)
        if not path.is_file():
            return None
        return path.read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        path = self._path(key)
        try:
            path.unlink()
            logger.info(f"Successfully deleted local file {path}")
        except FileNotFoundError:
            pass

    def version(self, key: str) -> Optional[str]:
        """mtime (ns) stands in for GCS's generation:metageneration."""
        path = self._path(key)
        try:
            return str(path.stat().st_mtime_ns)
        except FileNotFoundError:
            return None

    def delete_if_version(self, key: str, version: str) -> bool:
        """Delete only if unchanged since ``version``. False = it changed.
        Not atomic on local disk (dev and tests only)."""
        path = self._path(key)
        try:
            if str(path.stat().st_mtime_ns) != version:
                return False
            path.unlink()
        except FileNotFoundError:
            pass
        return True
    # -- direct uploads (routes/direct_upload.py) ----------------------------
    # The local provider plays the bucket's part in dev and tests: a chunked,
    # resumable PUT into ``<key>.part``, renamed to ``<key>`` once complete.

    def size(self, key: str) -> Optional[int]:
        path = self._path(key)
        return path.stat().st_size if path.is_file() else None

    def open_read(self, key: str, chunk_size: int):
        return open(self._path(key), "rb")

    def create_upload_session(self, key: str, size: int, content_type: str, origin: Optional[str]) -> Optional[str]:
        return None  # the route hands out its own local PUT URL

    def _part_path(self, key: str) -> Path:
        path = self._path(key)
        return path.with_name(path.name + ".part")

    def upload_offset(self, key: str) -> int:
        """Bytes received so far; the full size once the upload completed."""
        done = self.size(key)
        if done is not None:
            return done
        part = self._part_path(key)
        return part.stat().st_size if part.is_file() else 0

    def write_chunk(self, key: str, start: int, data: bytes, total: int) -> int:
        """Append ``data`` at ``start`` (must equal the current offset).
        Returns the new offset; at ``total`` the object is complete."""
        part = self._part_path(key)
        part.parent.mkdir(parents=True, exist_ok=True)
        current = part.stat().st_size if part.is_file() else 0
        if start != current:
            raise ValueError(f"chunk starts at {start}, expected {current}")
        if start + len(data) > total:
            raise ValueError("chunk runs past the declared size")
        with open(part, "ab") as f:
            f.write(data)
        offset = start + len(data)
        if offset == total:
            os.replace(part, self._path(key))
        return offset

    def move(self, src_key: str, dst_key: str) -> None:
        """Rename src -> dst, keeping an existing dst (same bytes) and dropping src."""
        src, dst = self._path(src_key), self._path(dst_key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_file():
            src.unlink(missing_ok=True)
        else:
            os.replace(src, dst)



class _GcsProvider:
    name = "gcs"
    label = "GCS storage upload failed"
    supports_retention = True

    def __init__(self, bucket_name: str, client: Any = None):
        self.bucket_name = bucket_name
        self._client = client
        self._bucket_obj: Any = None

    def _bucket(self):
        if self._bucket_obj is None:
            client = self._client
            if client is None:
                # Lazy: importing/constructing the real client needs ADC, so it
                # must never happen at import time or in tests (which inject one).
                from google.cloud import storage  # type: ignore

                client = storage.Client()
            self._bucket_obj = client.bucket(self.bucket_name)
        return self._bucket_obj

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    def put(self, key: str, content: bytes, content_type: str, overwrite: bool = True) -> None:
        blob = self._bucket().blob(key)
        blob.custom_time = self._now()
        try:
            # if_generation_match=0 == "create only if absent": two concurrent
            # uploads of identical bytes cannot clobber each other; the loser
            # gets a 412 which means "someone already wrote this key".
            blob.upload_from_string(
                content,
                content_type=content_type,
                if_generation_match=None if overwrite else 0,
            )
        except Exception as e:
            if not overwrite and _http_code(e) == 412:
                logger.info(f"GCS object {key} already exists (concurrent upload); keeping it.")
                return
            raise
        logger.info(f"Successfully uploaded {key} to GCS bucket '{self.bucket_name}'")

    def get(self, key: str) -> Optional[bytes]:
        try:
            return self._bucket().blob(key).download_as_bytes()
        except Exception as e:
            if _http_code(e) == 404:
                return None
            raise

    def exists(self, key: str) -> bool:
        return bool(self._bucket().blob(key).exists())

    def delete(self, key: str) -> None:
        try:
            self._bucket().blob(key).delete()
            logger.info(f"Successfully deleted {key} from GCS")
        except Exception as e:
            if _http_code(e) == 404:
                return
            raise

    def version(self, key: str) -> Optional[str]:
        """``generation:metageneration`` of the object, or None if absent.
        A rewrite changes the generation; ``touch`` (a customTime patch)
        bumps the metageneration."""
        blob = self._bucket().get_blob(key)
        if blob is None:
            return None
        return f"{blob.generation}:{blob.metageneration}"

    def delete_if_version(self, key: str, version: str) -> bool:
        """Delete only if the object is still at ``version`` (GCS
        preconditions, so no read-then-delete race). False = it changed
        (412): someone re-referenced or rewrote it since."""
        generation, metageneration = (int(p) for p in version.split(":", 1))
        try:
            self._bucket().blob(key).delete(
                if_generation_match=generation, if_metageneration_match=metageneration
            )
        except Exception as e:
            code = _http_code(e)
            if code == 412:
                return False
            if code == 404:
                return True
            raise
        logger.info(f"Deleted {key} from GCS (unchanged since {version})")
        return True

    def touch(self, key: str) -> bool:
        """customTime = now. False if the object does not exist (404)."""
        blob = self._bucket().blob(key)
        blob.custom_time = self._now()
        try:
            blob.patch()
        except Exception as e:
            if _http_code(e) == 404:
                return False
            raise
        return True

    def promote(self, src_key: str, dst_key: str) -> None:
        """Server-side copy src -> dst, customTime = now on the copy."""
        bucket = self._bucket()
        try:
            new_blob = bucket.copy_blob(
                bucket.blob(src_key), bucket, new_name=dst_key, if_generation_match=0
            )
        except Exception as e:
            code = _http_code(e)
            if code == 412:
                # dst already exists (already promoted, possibly concurrently).
                self.touch(dst_key)
                return
            if code == 404:
                # src is gone -- fine only if a previous promote already made dst.
                if self.touch(dst_key):
                    return
                raise FileNotFoundError(f"{src_key} not found; nothing to promote") from e
            raise
        # A server-side copy carries the SOURCE's customTime over (its clock is
        # possibly ~35d old), so the copy's own retention clock is set explicitly.
        new_blob.custom_time = self._now()
        new_blob.patch()
        logger.info(f"Promoted {src_key} -> {dst_key}")

    # -- direct uploads (routes/direct_upload.py) ----------------------------

    def size(self, key: str) -> Optional[int]:
        blob = self._bucket().get_blob(key)
        return None if blob is None else int(blob.size or 0)

    def open_read(self, key: str, chunk_size: int):
        # BlobReader: ranged GETs of chunk_size each, never the whole object.
        return self._bucket().blob(key).open("rb", chunk_size=chunk_size)

    def create_upload_session(self, key: str, size: int, content_type: str, origin: Optional[str]) -> Optional[str]:
        """A resumable upload session the browser PUTs to directly.

        No signBlob needed: the backend's own credentials start the session
        and the session URI is the browser's capability. ``size`` makes GCS
        refuse a byte more than declared; customTime puts an unclaimed
        object under the quote/ lifecycle rule like every other upload.
        """
        blob = self._bucket().blob(key)
        blob.custom_time = self._now()
        return blob.create_resumable_upload_session(
            content_type=content_type,
            size=size,
            origin=origin,
            # The browser sends the bytes, so the library has nothing to
            # verify; complete() hashes the stored object itself.
            checksum=None,
            if_generation_match=0,
        )

    def move(self, src_key: str, dst_key: str) -> None:
        """Server-side copy src -> dst (create-only), customTime = now, then
        delete src. An existing dst holds the same bytes (content key), so it
        is kept and only touched."""
        bucket = self._bucket()
        try:
            new_blob = bucket.copy_blob(bucket.blob(src_key), bucket, new_name=dst_key, if_generation_match=0)
            new_blob.custom_time = self._now()
            new_blob.patch()
        except Exception as e:
            if _http_code(e) != 412:
                raise
            self.touch(dst_key)
        self.delete(src_key)



# --------------------------------------------------------------------------


class StorageService:
    """
    Unified file storage abstraction -- see the module docstring.

    ``backend`` / ``gcs_bucket`` default to the STORAGE_BACKEND / GCS_BUCKET
    settings (read at call time). Pass ``gcs_client`` to inject a client (tests).
    """

    def __init__(
        self,
        upload_dir: str = "uploads",
        backend: Optional[str] = None,
        gcs_bucket: Optional[str] = None,
        gcs_client: Any = None,
    ):
        self.upload_dir = Path(upload_dir).resolve()
        self._backend_override = backend
        self._gcs_bucket_override = gcs_bucket
        self._gcs_client = gcs_client
        self._gcs_provider: Optional[_GcsProvider] = None
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    # -- provider selection -------------------------------------------------

    def _configured_backend(self) -> str:
        raw = self._backend_override if self._backend_override is not None else settings.STORAGE_BACKEND
        return (raw or "").strip().lower()

    def _provider(self):
        backend = self._configured_backend()
        if backend not in ("", "local", "gcs"):
            raise StorageConfigError(
                f"Unknown STORAGE_BACKEND '{backend}' (expected local or gcs)."
            )
        if backend == "gcs":
            bucket = self._gcs_bucket_override or settings.GCS_BUCKET
            if not bucket:
                raise StorageConfigError("STORAGE_BACKEND=gcs but GCS_BUCKET is not set.")
            if self._gcs_provider is None or self._gcs_provider.bucket_name != bucket:
                self._gcs_provider = _GcsProvider(bucket, self._gcs_client)
            return self._gcs_provider
        return _LocalProvider(self.upload_dir)

    # -- writes ---------------------------------------------------------------

    def store_file(self, filename: str, content: bytes, content_type: str) -> Tuple[bool, Optional[str]]:
        """
        Store ``content`` under the exact key ``filename`` (overwrites).

        If GCS is selected but the upload fails, returns (False, error) to fail
        loudly rather than silently writing to ephemeral local disk.
        """
        if not is_safe_key(filename):
            return False, "Security error: invalid path traversal detected."
        try:
            provider = self._provider()
        except StorageConfigError as e:
            logger.error(str(e))
            return False, str(e)
        try:
            provider.put(filename, content, content_type, overwrite=True)
            return True, None
        except StorageKeyError:
            return False, "Security error: invalid path traversal detected."
        except Exception as e:
            # ERROR level + exc_info=True: this is the actual silent-fallback-to-
            # disk bug's failure site. Once SENTRY_DSN is configured (main.py),
            # sentry-sdk's LoggingIntegration turns every ERROR-level record
            # into a Sentry event on its own -- no separate paging mechanism.
            if provider.name == "local":
                return False, f"{provider.label}: {str(e)}"
            logger.error(f"{provider.label} for {filename}: {e}", exc_info=True)
            return False, f"{provider.label}: {str(e)}"

    def exists(self, key: str) -> bool:
        if not is_safe_key(key):
            return False
        return bool(self._provider().exists(key))

    def store_deduped(self, content: bytes, ext: str, content_type: str) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Content-addressed store: key = ``quote/<sha256><ext>``.

        If that object (or, on GCS, its promoted ``order/`` twin) already
        exists, NO write happens -- the object is just ``touch``ed so its
        retention clock restarts, and the same key is returned. Returns
        ``(ok, key, error)``.

        Race: two concurrent first-time uploads of the same bytes can both see
        "absent"; the GCS write uses if_generation_match=0 so the loser is a
        no-op, and local writes are atomic renames of identical bytes.
        """
        try:
            key = content_key(content, ext)
        except ValueError as e:
            return False, None, str(e)
        try:
            provider = self._provider()
        except StorageConfigError as e:
            logger.error(str(e))
            return False, None, str(e)

        try:
            candidates = [key]
            if provider.supports_retention:
                candidates.append(order_key_for(key))
            for cand in candidates:
                if provider.exists(cand):
                    if self._touch(provider, cand):
                        logger.info(f"Dedupe hit: {cand} already stored, skipped write.")
                        return True, key, None
                    # Vanished between exists() and touch() (lifecycle delete): rewrite.
                    break
            provider.put(key, content, content_type, overwrite=False)
            return True, key, None
        except StorageKeyError:
            return False, None, "Security error: invalid path traversal detected."
        except Exception as e:
            logger.error(f"{provider.label} for {key}: {e}", exc_info=True)
            return False, None, f"{provider.label}: {str(e)}"

    # -- retention primitives ---------------------------------------------------

    @staticmethod
    def _touch(provider, key: str) -> bool:
        if not provider.supports_retention:
            return True
        if not key.startswith((QUOTE_PREFIX, ORDER_PREFIX)):
            return True  # legacy/other keys are outside the lifecycle prefixes: no clock to restart
        if provider.touch(key):
            return True
        # Mirror the read fallback: once a file was promoted and its quote/ copy
        # expired, only order/<x> exists -- re-referencing it must keep THAT alive.
        if key.startswith(QUOTE_PREFIX):
            return provider.touch(order_key_for(key))
        return False

    def touch(self, key: str) -> bool:
        """
        Restart ``key``'s retention clock (GCS: customTime = now). No-op on
        local. Returns False if the object no longer exists; raises on
        unexpected storage errors (caller decides whether that is fatal).
        """
        if not is_safe_key(key):
            raise StorageKeyError(key)
        return self._touch(self._provider(), key)

    def promote_to_order(self, key: str) -> str:
        """
        Copy ``quote/<x>`` -> ``order/<x>`` (server-side, customTime = now) so
        the file outlives the quote's 30-day expiry, and return the new key.
        Idempotent. Returns ``key`` unchanged where there is nothing to do
        (non-GCS provider, or a legacy key outside ``quote/``). Raises
        FileNotFoundError if the source is gone and was never promoted.
        """
        if not is_safe_key(key):
            raise StorageKeyError(key)
        provider = self._provider()
        if not provider.supports_retention:
            return key
        if not key.startswith(QUOTE_PREFIX):
            if not key.startswith(ORDER_PREFIX):
                # A legacy flat key: nothing to copy and the lifecycle never
                # touches it -- but say so, never silently.
                logger.warning(
                    f"promote_to_order: '{key}' is a legacy flat key, not quote/<x>; "
                    f"nothing promoted (STORAGE_BACKEND={provider.name})."
                )
            return key
        dst = order_key_for(key)
        provider.promote(key, dst)
        return dst

    # -- reads ----------------------------------------------------------------

    @staticmethod
    def _read_candidates(key: str) -> List[str]:
        """Keys to try, in order. ``quote/<x>`` falls back to ``order/<x>`` (a
        promoted file stays downloadable after the quote copy expires). A bare
        ``<sha256>.<ext>`` -- what a client gets by taking the last segment of a
        proxy URL -- is resolved against both prefixes. Legacy flat keys: as-is."""
        if key.startswith(QUOTE_PREFIX):
            return [key, ORDER_PREFIX + key[len(QUOTE_PREFIX):]]
        if _BARE_CONTENT_NAME.match(key):
            return [QUOTE_PREFIX + key, ORDER_PREFIX + key]
        return [key]

    def get_file_content(self, filename: str) -> Tuple[Optional[bytes], Optional[str], int]:
        """
        Retrieve file bytes payload.
        Returns (content_bytes, error_message, status_code)
        """
        if not is_safe_key(filename):
            return None, "Invalid filename.", 400
        try:
            provider = self._provider()
        except StorageConfigError as e:
            logger.error(str(e))
            return None, str(e), 500

        provider_error: Optional[str] = None
        for cand in self._read_candidates(filename):
            try:
                data = provider.get(cand)
            except StorageKeyError:
                return None, "Invalid filename.", 400
            except Exception as e:
                if provider.name == "local":
                    return None, f"Failed to read local file: {str(e)}", 500
                # A real provider failure (outage, auth, 5xx) is NOT "missing":
                # remember it, keep trying the remaining keys, and if nothing
                # serves the file report 500 rather than a fake 404.
                logger.error(f"{provider.name} download error for {cand}: {e}", exc_info=True)
                provider_error = provider_error or str(e)
                continue
            if data is not None:
                return data, None, 200

        if provider_error:
            return None, provider_error, 500
        return None, "File not found in storage.", 404

    def delete(self, key: str) -> bool:
        """
        Delete an object from storage. Treats 'already missing' (404) as success.
        Returns True if deleted or already missing, False if a real provider error occurred.
        """
        if not is_safe_key(key):
            raise StorageKeyError(key)
        try:
            provider = self._provider()
            provider.delete(key)
            return True
        except StorageKeyError:
            raise
        except StorageConfigError as e:
            logger.error(str(e))
            return False
        except Exception as e:
            logger.error(f"{provider.label} delete error for {key}: {e}", exc_info=True)
            return False

    # -- conditional delete (the retention job) --------------------------------

    def object_version(self, key: str) -> Optional[str]:
        """A token that changes whenever ``key`` is rewritten or touched
        (GCS ``generation:metageneration``; local mtime), or None if the
        object does not exist. Raises on provider errors."""
        if not is_safe_key(key):
            raise StorageKeyError(key)
        return self._provider().version(key)

    def delete_if_unchanged(self, key: str, version: Optional[str]) -> str:
        """Delete ``key`` only if it is still at ``version`` (from
        object_version). Returns:

        * ``"deleted"`` -- deleted, or it was absent then and still is;
        * ``"changed"`` -- touched, rewritten or (re)created since: keep it;
        * ``"failed"``  -- a provider error (logged).

        An object absent when its version was taken is never deleted: if it
        exists now, a new upload created it.
        """
        if not is_safe_key(key):
            raise StorageKeyError(key)
        try:
            provider = self._provider()
            if version is None:
                return "changed" if provider.exists(key) else "deleted"
            return "deleted" if provider.delete_if_version(key, version) else "changed"
        except StorageKeyError:
            raise
        except Exception as e:
            logger.error(f"Conditional delete error for {key}: {e}", exc_info=True)
            return "failed"


    # -- direct uploads (routes/direct_upload.py, Metorite 1569) --------------
    # These raise on provider errors; the route turns them into responses.

    @property
    def provider_name(self) -> str:
        return self._provider().name

    def _checked(self, key: str):
        if not is_safe_key(key):
            raise StorageKeyError(key)
        return self._provider()

    def create_direct_upload_session(
        self, key: str, size: int, content_type: str, origin: Optional[str]
    ) -> Optional[str]:
        """GCS: a resumable session URI for ``key``. Local: None (the route
        serves its own chunked PUT endpoint instead)."""
        return self._checked(key).create_upload_session(key, size, content_type, origin)

    def object_size(self, key: str) -> Optional[int]:
        """Size in bytes of exactly ``key`` (no quote/order fallback), or None."""
        return self._checked(key).size(key)

    def resolve_readable(self, key: str) -> Optional[Tuple[str, int]]:
        """(stored key, size) of the object a read of ``key`` would serve,
        using the same quote/ -> order/ fallback as get_file_content."""
        if not is_safe_key(key):
            return None
        provider = self._provider()
        for cand in self._read_candidates(key):
            size = provider.size(cand)
            if size is not None:
                return cand, size
        return None

    def open_reader(self, key: str, chunk_size: int):
        """A binary file-like object over ``key``; reading it fetches at most
        about ``chunk_size`` bytes at a time. Use as a context manager."""
        return self._checked(key).open_read(key, chunk_size)

    def iter_chunks(self, key: str, chunk_size: int):
        """Yield ``key``'s bytes in chunks of at most ``chunk_size``."""
        with self.open_reader(key, chunk_size) as reader:
            while chunk := reader.read(chunk_size):
                yield chunk

    def local_upload_offset(self, key: str) -> int:
        provider = self._checked(key)
        if provider.name != "local":
            raise StorageConfigError("Local chunked uploads exist only with STORAGE_BACKEND=local.")
        return provider.upload_offset(key)

    def local_write_chunk(self, key: str, start: int, data: bytes, total: int) -> int:
        provider = self._checked(key)
        if provider.name != "local":
            raise StorageConfigError("Local chunked uploads exist only with STORAGE_BACKEND=local.")
        return provider.write_chunk(key, start, data, total)

    def adopt_direct_upload(self, session_key: str, sha256_hex: str, ext: str) -> str:
        """Move a checked direct upload to its content-addressed key
        (``quote/<sha256><ext>``, what store_deduped would have used) and
        return that key. If the content key, or its promoted order/ twin,
        already exists the upload is a dedupe hit: that object is touched and
        the session object deleted, so no second copy is ever kept."""
        provider = self._checked(session_key)
        ext = (ext or "").lower()
        if not _EXT.match(ext):
            raise ValueError(f"Invalid file extension '{ext}'.")
        if not re.fullmatch(r"[0-9a-f]{64}", sha256_hex or ""):
            raise ValueError("sha256 must be 64 lowercase hex characters.")
        key = f"{QUOTE_PREFIX}{sha256_hex}{ext}"
        candidates = [key]
        if provider.supports_retention:
            candidates.append(order_key_for(key))
        for cand in candidates:
            if provider.exists(cand) and self._touch(provider, cand):
                logger.info(f"Direct upload dedupe hit: {cand} already stored.")
                provider.delete(session_key)
                return key
        provider.move(session_key, key)
        logger.info(f"Direct upload {session_key} stored as {key}")
        return key


# Global storage service instance
storage_service = StorageService()
