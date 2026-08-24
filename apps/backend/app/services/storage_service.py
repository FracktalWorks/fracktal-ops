import os
from pathlib import Path
import logging
from typing import Optional, Tuple, BinaryIO
from io import BytesIO

logger = logging.getLogger("uvicorn")


class StorageService:
    """
    Unified File Storage Provider Abstraction.
    Supports Supabase Storage with Local Disk Storage fallback (for local dev).
    """

    def __init__(self, upload_dir: str = "uploads", bucket_name: str = "models"):
        self.upload_dir = Path(upload_dir).resolve()
        self.bucket_name = bucket_name
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    def _get_supabase_client(self):
        try:
            from app.api.core.supabase import supabase
            return supabase
        except Exception:
            return None

    def store_file(self, filename: str, content: bytes, content_type: str) -> Tuple[bool, Optional[str]]:
        """
        Store a file bytes payload using the active storage backend:
        1. Supabase Storage (when SUPABASE_URL and SUPABASE_KEY are configured).
        2. Local Disk Storage fallback (when no cloud credentials are set, e.g. local dev).

        If Supabase Storage is configured but upload fails, returns (False, error) to fail loudly
        rather than silently writing to ephemeral local disk.
        """
        supabase_client = self._get_supabase_client()
        if supabase_client:
            try:
                supabase_client.storage.from_(self.bucket_name).upload(
                    path=filename,
                    file=content,
                    file_options={"content-type": content_type, "upsert": "true"}
                )
                logger.info(f"Successfully uploaded {filename} to Supabase storage bucket '{self.bucket_name}'")
                return True, None
            except Exception as e:
                # ERROR level + exc_info=True: this is the actual
                # silent-fallback-to-disk bug's failure site — the caller
                # (upload.py) already fails loudly in the HTTP response,
                # but nothing paged anyone when this happened until now.
                # Once SENTRY_DSN is configured (main.py), sentry-sdk's
                # LoggingIntegration turns every ERROR-level log record
                # into a Sentry event on its own — no separate paging
                # mechanism needed. exc_info=True attaches the real
                # traceback/exception object so Sentry groups and displays
                # this as a proper exception event, not just a bare string.
                logger.error(f"Supabase storage upload failed for {filename}: {e}", exc_info=True)
                return False, f"Supabase storage upload failed: {str(e)}"

        # Local storage fallback (used only when no cloud client is configured)
        try:
            local_path = (self.upload_dir / filename).resolve()
            if self.upload_dir not in local_path.parents and local_path != self.upload_dir:
                return False, "Security error: invalid path traversal detected."
            with open(local_path, "wb") as f:
                f.write(content)
            logger.info(f"Successfully stored {filename} to local storage at {local_path}")
            return True, None
        except Exception as e:
            return False, f"Failed to store file locally: {str(e)}"

    def get_file_content(self, filename: str) -> Tuple[Optional[bytes], Optional[str], int]:
        """
        Retrieve file bytes payload.
        Returns (content_bytes, error_message, status_code)
        """
        supabase_client = self._get_supabase_client()
        if supabase_client:
            try:
                res = supabase_client.storage.from_(self.bucket_name).download(filename)
                if res:
                    return res, None, 200
            except Exception as e:
                error_msg = str(e)
                if "StorageApiError" in type(e).__name__ or "not_found" in error_msg or "not found" in error_msg.lower():
                    logger.debug(f"File {filename} not found in Supabase storage.")
                else:
                    logger.warning(f"Supabase download error for {filename}: {e}")

        # Local storage fallback check
        local_path = (self.upload_dir / filename).resolve()
        if self.upload_dir not in local_path.parents and local_path != self.upload_dir:
            return None, "Invalid filename.", 400

        if local_path.exists():
            try:
                with open(local_path, "rb") as f:
                    return f.read(), None, 200
            except Exception as e:
                return None, f"Failed to read local file: {str(e)}", 500

        return None, "File not found in storage.", 404


# Global storage service instance
storage_service = StorageService()
