"""
Object storage for customer model files (STL/STEP/...).

Providers (selected by env ``STORAGE_BACKEND`` = local | supabase | gcs):

* ``local``    -- disk under ``uploads/`` (dev only; ephemeral on Cloud Run).
* ``supabase`` -- Supabase Storage bucket ``models`` (the historical prod backend).
* ``gcs``      -- Google Cloud Storage, bucket from ``GCS_BUCKET``, Application
                  Default Credentials. Opt-in ONLY -- never auto-selected.

``STORAGE_BACKEND`` unset keeps exactly the pre-GCS behavior: Supabase when
SUPABASE_URL + SUPABASE_KEY are configured, else local disk.

Key layout when STORAGE_BACKEND is gcs or local (content-addressed, see
``store_deduped``; unset/supabase keep the legacy ``<uuid><ext>`` flat keys):

    quote/<sha256hex><ext>   uploaded for a quote; the bucket lifecycle rule
                             expires it ``daysSinceCustomTime > 35``
    order/<sha256hex><ext>   copied here by ``promote_to_order`` when an order
                             is created, expires ``daysSinceCustomTime > 365``

Legacy flat keys (``<uuid>.stl``, written before this change) are never touched
by the lifecycle rules (they match neither prefix). Under STORAGE_BACKEND=gcs
those files still live in Supabase, so reads of a legacy key that misses in GCS
fall back to a READ-ONLY Supabase download when SUPABASE_URL + SUPABASE_KEY are
configured (nothing is ever written to or deleted from Supabase); without
Supabase configured such a key is a plain 404. Keep the Supabase project until
old quotes/orders age out or the objects are migrated.

Retention primitives (``touch`` / ``promote_to_order``) only do real work on
``gcs`` -- on ``local``/``supabase`` they are harmless no-ops.
"""

import hashlib
import logging
import os
import re
import tempfile
import uuid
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


def _is_legacy_key(key: str) -> bool:
    """A pre-cutover flat key (``<uuid>.stl``): no prefix, not a bare content name."""
    return "/" not in key and not _BARE_CONTENT_NAME.match(key)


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


class _SupabaseProvider:
    name = "supabase"
    label = "Supabase storage upload failed"
    supports_retention = False

    def __init__(self, client: Any, bucket_name: str):
        self.client = client
        self.bucket_name = bucket_name

    def _bucket(self):
        return self.client.storage.from_(self.bucket_name)

    def put(self, key: str, content: bytes, content_type: str, overwrite: bool = True) -> None:
        try:
            self._bucket().upload(
                path=key,
                file=content,
                file_options={"content-type": content_type, "upsert": "true"},
            )
            logger.info(f"Successfully uploaded {key} to Supabase storage bucket '{self.bucket_name}'")
        except Exception as e:
            status = str(getattr(e, "status", getattr(e, "status_code", getattr(e, "code", ""))))
            msg = str(e).lower()

            is_quota_error = (
                status in ("402", "403") and "quota" in msg
                or "exceed_storage_size_quota" in msg
                or "'dict' object has no attribute 'text'" in msg
            )

            if is_quota_error:
                raise StorageConfigError("Supabase rejected the upload (likely 402 exceed_storage_size_quota). Please check your Supabase project's storage usage.") from e
            raise

    @staticmethod
    def _is_not_found(e: BaseException) -> bool:
        """Supabase reports a missing object as a StorageApiError with status
        404 -- or 400 (private buckets / older storage servers). Everything
        else (5xx, auth, connection/timeouts) is a real provider error."""
        status = str(getattr(e, "status", ""))
        msg = str(e).lower()
        return status in ("400", "404") or "not_found" in msg or "not found" in msg

    def get(self, key: str) -> Optional[bytes]:
        """bytes, or None if the object does not exist. Any other failure
        raises, so callers can tell a real outage (500) from a missing file (404)."""
        try:
            res = self._bucket().download(key)
        except Exception as e:
            if self._is_not_found(e):
                logger.debug(f"File {key} not found in Supabase storage.")
                return None
            raise
        return res if res else None

    def exists(self, key: str) -> bool:
        try:
            return bool(self._bucket().exists(key))
        except Exception as e:
            # Existence is only a dedupe optimisation here: on doubt, re-upload
            # (put uses upsert, so writing identical bytes again is idempotent).
            logger.warning(f"Supabase exists() check failed for {key}: {e}")
            return False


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


# --------------------------------------------------------------------------


class StorageService:
    """
    Unified file storage abstraction -- see the module docstring.

    ``backend`` / ``gcs_bucket`` default to the STORAGE_BACKEND / GCS_BUCKET
    settings (read at call time). Pass ``backend=""`` to force the unset
    (auto) behavior regardless of the environment, ``gcs_client`` to inject a
    client (tests).
    """

    def __init__(
        self,
        upload_dir: str = "uploads",
        bucket_name: str = "models",
        backend: Optional[str] = None,
        gcs_bucket: Optional[str] = None,
        gcs_client: Any = None,
    ):
        self.upload_dir = Path(upload_dir).resolve()
        self.bucket_name = bucket_name
        self._backend_override = backend
        self._gcs_bucket_override = gcs_bucket
        self._gcs_client = gcs_client
        self._gcs_provider: Optional[_GcsProvider] = None
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    # -- provider selection -------------------------------------------------

    def _get_supabase_client(self):
        try:
            from app.api.core.supabase import supabase
            return supabase
        except Exception:
            return None

    def _configured_backend(self) -> str:
        raw = self._backend_override if self._backend_override is not None else settings.STORAGE_BACKEND
        return (raw or "").strip().lower()

    def _provider(self):
        backend = self._configured_backend()
        if backend not in ("", "local", "supabase", "gcs"):
            raise StorageConfigError(
                f"Unknown STORAGE_BACKEND '{backend}' (expected local, supabase or gcs)."
            )
        if backend == "gcs":
            bucket = self._gcs_bucket_override or settings.GCS_BUCKET
            if not bucket:
                raise StorageConfigError("STORAGE_BACKEND=gcs but GCS_BUCKET is not set.")
            if self._gcs_provider is None or self._gcs_provider.bucket_name != bucket:
                self._gcs_provider = _GcsProvider(bucket, self._gcs_client)
            return self._gcs_provider
        if backend == "local":
            return _LocalProvider(self.upload_dir)
        client = self._get_supabase_client()
        if backend == "supabase" and not client:
            raise StorageConfigError("STORAGE_BACKEND=supabase but SUPABASE_URL/SUPABASE_KEY are not configured.")
        if client:
            return _SupabaseProvider(client, self.bucket_name)
        return _LocalProvider(self.upload_dir)  # unset + nothing configured

    # -- writes ---------------------------------------------------------------

    def store_file(self, filename: str, content: bytes, content_type: str) -> Tuple[bool, Optional[str]]:
        """
        Store ``content`` under the exact key ``filename`` (overwrites).

        If a cloud provider is selected/configured but the upload fails, returns
        (False, error) to fail loudly rather than silently writing to ephemeral
        local disk.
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

        Content addressing applies ONLY when STORAGE_BACKEND is explicitly
        ``gcs`` or ``local``. With it unset (the legacy production default) or
        ``supabase``, this is exactly the pre-change flow: a fresh
        ``<uuid><ext>`` flat key written with ``store_file`` -- no existence
        check, no key-layout change, no extra request.
        """
        if self._configured_backend() not in ("gcs", "local"):
            legacy_key = f"{uuid.uuid4()}{ext}"
            ok, err = self.store_file(legacy_key, content, content_type)
            return (True, legacy_key, None) if ok else (False, None, err)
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
        local/supabase. Returns False if the object no longer exists; raises on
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
                # A legacy flat key on GCS (file still in Supabase): nothing to copy
                # and the lifecycle never touches it -- but say so, never silently.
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

        # Supabase deployments historically fall back to local disk on a miss.
        readers = [provider]
        if provider.name == "supabase":
            readers.append(_LocalProvider(self.upload_dir))

        provider_error: Optional[str] = None
        for cand in self._read_candidates(filename):
            cand_readers = readers
            if provider.name == "gcs" and _is_legacy_key(cand):
                # Files uploaded before the GCS cutover still live in Supabase.
                # READ-ONLY fallback (download only -- nothing is ever written to
                # or deleted from Supabase); absent creds -> plain 404 below.
                sb_client = self._get_supabase_client()
                if sb_client:
                    cand_readers = readers + [_SupabaseProvider(sb_client, self.bucket_name)]
            for reader in cand_readers:
                try:
                    data = reader.get(cand)
                except StorageKeyError:
                    return None, "Invalid filename.", 400
                except Exception as e:
                    if reader.name == "local":
                        return None, f"Failed to read local file: {str(e)}", 500
                    # A real provider failure (outage, auth, 5xx) is NOT "missing":
                    # remember it, keep trying the remaining readers/keys, and if
                    # nothing serves the file report 500 rather than a fake 404.
                    logger.error(f"{reader.name} download error for {cand}: {e}", exc_info=True)
                    provider_error = provider_error or str(e)
                    continue
                if data is not None:
                    return data, None, 200

        if provider_error:
            return None, provider_error, 500
        return None, "File not found in storage.", 404


# Global storage service instance
storage_service = StorageService()
