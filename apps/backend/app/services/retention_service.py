import logging
from datetime import datetime, timedelta, timezone
from typing import List, Any
from app.api.core.db import db
from app.services.storage_service import storage_service, key_from_file_url, _is_legacy_key

logger = logging.getLogger("uvicorn")


class RetentionService:
    def __init__(self, quote_retention_days: int = 35, order_retention_days: int = 365):
        self.quote_retention_days = quote_retention_days
        self.order_retention_days = order_retention_days

    async def _is_file_url_retained(self, file_url: str, now: datetime) -> bool:
        """
        Check if any active business record still needs this fileUrl or its geometryHash.
        """
        quote_cutoff = now - timedelta(days=self.quote_retention_days)
        order_cutoff = now - timedelta(days=self.order_retention_days)

        all_files = await db.uploadedfile.find_many(where={"fileUrl": file_url})
        geometry_hashes = set()
        for f in all_files:
            if f.uploadedAt > quote_cutoff:
                return True
            if f.geometryHash:
                geometry_hashes.add(f.geometryHash)

        quotes = []
        q_by_folder = await db.quotelineitem.find_many(where={"folderPath": file_url})
        quotes.extend(q_by_folder)
        for gh in geometry_hashes:
            q_by_hash = await db.quotelineitem.find_many(where={"geometryHash": gh})
            quotes.extend(q_by_hash)

        for q in quotes:
            if q.expiresAt and q.expiresAt > now:
                return True
            if q.createdAt > quote_cutoff:
                return True
            if q.orderId:
                order = await db.order.find_unique(where={"id": q.orderId})
                if order and order.createdAt > order_cutoff:
                    return True

        order_items = await db.orderitem.find_many(where={"folderPath": file_url})
        for oi in order_items:
            order = await db.order.find_unique(where={"id": oi.orderId})
            if order and order.createdAt > order_cutoff:
                return True

        project_items = await db.projectitem.find_many(where={"fileUrl": file_url})
        for pi in project_items:
            project = await db.project.find_unique(where={"id": pi.projectId})
            if project and project.createdAt > quote_cutoff:
                return True

        return False

    async def cleanup_unreferenced_files(self, dry_run: bool = False, batch_limit: int = 100) -> dict:
        """
        Finds UploadedFile rows older than quote_retention_days. If they and all other
        references to their storage object are expired, the object is deleted from storage,
        and the DB rows are deleted.
        """
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=self.quote_retention_days)

        candidates = await db.uploadedfile.find_many(
            where={"uploadedAt": {"lt": cutoff}},
            take=batch_limit,
            order={"uploadedAt": "asc"}
        )

        deleted_count = 0
        failed_count = 0
        skipped_count = 0

        url_to_candidates = {}
        for c in candidates:
            if not c.fileUrl:
                continue
            url_to_candidates.setdefault(c.fileUrl, []).append(c)

        from starlette.concurrency import run_in_threadpool

        for file_url, files in url_to_candidates.items():
            key = key_from_file_url(file_url)
            if not key:
                skipped_count += len(files)
                continue

            if _is_legacy_key(key):
                logger.debug(f"Skipping legacy key {key}")
                skipped_count += len(files)
                continue

            retained = await self._is_file_url_retained(file_url, now)
            if retained:
                logger.debug(f"File {file_url} is still retained")
                skipped_count += len(files)
                continue

            if dry_run:
                logger.info(f"DRY RUN: would delete storage key {key} and {len(files)} DB rows")
                deleted_count += len(files)
                continue

            success = await run_in_threadpool(storage_service.delete, key)
            if not success:
                logger.warning(f"Storage deletion failed for {key}, not deleting DB rows")
                failed_count += len(files)
                continue

            for f in files:
                try:
                    await db.dfmshadowresult.delete_many(where={"uploadedFileId": f.id})
                    await db.uploadedfile.delete(where={"id": f.id})
                    deleted_count += 1
                except Exception as e:
                    logger.error(f"Failed to delete UploadedFile {f.id}: {e}", exc_info=True)
                    failed_count += 1

        return {
            "processed": len(candidates),
            "deleted": deleted_count,
            "failed": failed_count,
            "skipped": skipped_count
        }

retention_service = RetentionService()
