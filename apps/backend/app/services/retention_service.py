import logging
from datetime import datetime, timedelta, timezone
from typing import List, Any
from app.api.core.db import db
from app.services.storage_service import storage_service, key_from_file_url

logger = logging.getLogger("uvicorn")


from app.api.routes.app_settings import get_app_setting

class RetentionService:
    async def get_quote_retention_days(self) -> int:
        val = await get_app_setting(
            "quote_retention_days", 
            default="35", 
            description="Days to retain files for quotes. GCS lifecycle rule acts as a 90-day fail-safe."
        )
        try:
            return int(val)
        except ValueError:
            return 35

    async def get_delivered_order_retention_days(self) -> int:
        val = await get_app_setting(
            "delivered_order_retention_days", 
            default="21", 
            description="Days to retain files after an order is delivered."
        )
        try:
            return int(val)
        except ValueError:
            return 21

    async def _is_file_url_retained(self, file_url: str, now: datetime, quote_days: int, delivered_days: int) -> bool:
        """
        Check if any active business record still needs this fileUrl or its geometryHash.
        """
        quote_cutoff = now - timedelta(days=quote_days)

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
                if order:
                    if order.status in ("cancelled", "refunded"):
                        if q.createdAt > quote_cutoff:
                            return True
                    else:
                        if order.status != "delivered":
                            return True
                        if order.deliveredAt:
                            delivered_cutoff = now - timedelta(days=delivered_days)
                            if order.deliveredAt > delivered_cutoff:
                                return True
                        else:
                            # Delivered but no timestamp? Fallback to updatedAt + delivered_days
                            delivered_cutoff = now - timedelta(days=delivered_days)
                            if order.updatedAt > delivered_cutoff:
                                return True

        order_items = await db.orderitem.find_many(where={"folderPath": file_url})
        for oi in order_items:
            order = await db.order.find_unique(where={"id": oi.orderId})
            if order:
                if order.status in ("cancelled", "refunded"):
                    if oi.createdAt > quote_cutoff:
                        return True
                else:
                    if order.status != "delivered":
                        return True
                    if order.deliveredAt:
                        delivered_cutoff = now - timedelta(days=delivered_days)
                        if order.deliveredAt > delivered_cutoff:
                            return True
                    else:
                        delivered_cutoff = now - timedelta(days=delivered_days)
                        if order.updatedAt > delivered_cutoff:
                            return True

        # Decided 2026-10-05 (Pavan, #213): a project protects its files for the
        # same 35-day window as a quote, counted from the project's LAST
        # activity (updatedAt), not forever. Every upload session creates a
        # project, so "any project reference keeps the file" meant nothing
        # was ever deleted. Any edit -- adding a part, a status change by staff
        # -- bumps updatedAt and restarts the clock, so a file is only removed
        # after 35 days in which nobody touched the project. Orders keep their
        # own rules above (active = kept, delivered = 21 days).
        project_items = await db.projectitem.find_many(
            where={"fileUrl": file_url}, include={"project": True}
        )
        for pi in project_items:
            project = getattr(pi, "project", None)
            last_activity = getattr(project, "updatedAt", None) or getattr(pi, "createdAt", None)
            if last_activity is None or last_activity > quote_cutoff:
                return True

        return False

    async def cleanup_unreferenced_files(self, dry_run: bool = False, batch_limit: int = 100) -> dict:
        """
        Finds UploadedFile rows older than quote_retention_days. If they and all other
        references to their storage object are expired, the object is deleted from storage,
        and the DB rows are deleted.
        """
        quote_days = await self.get_quote_retention_days()
        delivered_days = await self.get_delivered_order_retention_days()

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=quote_days)

        # N+1 queries here are intentional for small batch_limit. The current batch limit
        # keeps this cheap enough to execute sequentially without memory bloat. If
        # batch_limit is substantially increased later, the query strategy must be redesigned.
        candidates = await db.uploadedfile.find_many(
            where={
                "uploadedAt": {"lt": cutoff},
                "OR": [
                    {"retentionCheckedAt": None},
                    {"retentionCheckedAt": {"lt": now - timedelta(days=1)}}
                ]
            },
            take=batch_limit,
            order=[
                {"retentionCheckedAt": {"sort": "asc", "nulls": "first"}},
                {"uploadedAt": "asc"},
                {"id": "asc"}
            ]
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

            retained = await self._is_file_url_retained(file_url, now, quote_days, delivered_days)
            if retained:
                logger.debug(f"File {file_url} is still retained")
                skipped_count += len(files)
                # If retained, touch it so its retentionCheckedAt moves forward, 
                # preventing the loop stall problem by paginating past it without mutating uploadedAt.
                # Crucially, we must also touch the storage object to update its customTime,
                # preventing the GCS fail-safe lifecycle rule from deleting it.
                if not dry_run:
                    try:
                        await run_in_threadpool(storage_service.touch, key)
                    except Exception as e:
                        logger.error(f"Failed to touch storage object {key}: {e}")
                    for f in files:
                        try:
                            await db.uploadedfile.update(
                                where={"id": f.id},
                                data={"retentionCheckedAt": now}
                            )
                        except Exception as e:
                            logger.error(f"Failed to touch UploadedFile {f.id}: {e}")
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

            all_files_to_delete = await db.uploadedfile.find_many(where={"fileUrl": file_url})
            for f in all_files_to_delete:
                try:
                    await db.dfmshadowresult.delete_many(where={"uploadedFileId": f.id})
                    await db.uploadedfile.delete(where={"id": f.id})
                    # Use deleted_count to reflect actual deleted DB rows across all batches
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
