import logging
from datetime import datetime, timedelta, timezone
from typing import List, Any, Tuple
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

    async def _check_file_retention(self, file_url: str, now: datetime, quote_days: int, delivered_days: int) -> Tuple[bool, str]:
        """
        Returns (retained: bool, file_type: str)
        file_type is one of: "ordered", "saved_project", "quote"
        """
        quote_cutoff = now - timedelta(days=quote_days)
        
        all_files = await db.uploadedfile.find_many(where={"fileUrl": file_url})
        geometry_hashes = set()
        for f in all_files:
            if f.geometryHash:
                geometry_hashes.add(f.geometryHash)

        quotes = []
        q_by_folder = await db.quotelineitem.find_many(where={"folderPath": file_url})
        quotes.extend(q_by_folder)
        for gh in geometry_hashes:
            q_by_hash = await db.quotelineitem.find_many(where={"geometryHash": gh})
            quotes.extend(q_by_hash)

        order_items = await db.orderitem.find_many(where={"folderPath": file_url})
        
        project_items = await db.projectitem.find_many(
            where={"fileUrl": file_url}, include={"project": True}
        )

        has_orders = len(order_items) > 0 or any(q.orderId for q in quotes)
        has_projects = len(project_items) > 0

        if has_orders:
            file_type = "ordered"
        elif has_projects:
            file_type = "saved_project"
        else:
            file_type = "quote"

        # Check if recently uploaded
        for f in all_files:
            if f.uploadedAt > quote_cutoff:
                return True, file_type

        # Check quotes and orders
        for q in quotes:
            if q.expiresAt and q.expiresAt > now:
                return True, file_type
            if q.createdAt > quote_cutoff:
                return True, file_type
            if q.orderId:
                order = await db.order.find_unique(where={"id": q.orderId})
                if order:
                    if order.status in ("cancelled", "refunded"):
                        if q.createdAt > quote_cutoff:
                            return True, file_type
                    else:
                        if order.status != "delivered":
                            return True, file_type
                        if order.deliveredAt:
                            delivered_cutoff = now - timedelta(days=delivered_days)
                            if order.deliveredAt > delivered_cutoff:
                                return True, file_type
                        else:
                            # Delivered but no timestamp? Fallback to updatedAt + delivered_days
                            delivered_cutoff = now - timedelta(days=delivered_days)
                            if order.updatedAt > delivered_cutoff:
                                return True, file_type

        for oi in order_items:
            order = await db.order.find_unique(where={"id": oi.orderId})
            if order:
                if order.status in ("cancelled", "refunded"):
                    if oi.createdAt > quote_cutoff:
                        return True, file_type
                else:
                    if order.status != "delivered":
                        return True, file_type
                    if order.deliveredAt:
                        delivered_cutoff = now - timedelta(days=delivered_days)
                        if order.deliveredAt > delivered_cutoff:
                            return True, file_type
                    else:
                        delivered_cutoff = now - timedelta(days=delivered_days)
                        if order.updatedAt > delivered_cutoff:
                            return True, file_type

        for pi in project_items:
            project = getattr(pi, "project", None)
            last_activity = getattr(project, "updatedAt", None) or getattr(pi, "createdAt", None)
            if last_activity is None or last_activity > quote_cutoff:
                return True, file_type

        return False, file_type

    async def cleanup_unreferenced_files(self, dry_run: bool = False, batch_limit: int = 1000) -> dict:
        quote_days = await self.get_quote_retention_days()
        delivered_days = await self.get_delivered_order_retention_days()

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=quote_days)

        stats = {
            "quote_inspected": 0,
            "quote_eligible": 0,
            "ordered_inspected": 0,
            "ordered_eligible": 0,
            "saved_project_skipped": 0,
            "storage_deleted": 0,
            "db_deleted": 0,
            "errors": 0
        }

        total_processed = 0
        last_id = None
        
        from starlette.concurrency import run_in_threadpool

        while total_processed < batch_limit:
            chunk_size = min(100, batch_limit - total_processed)
            
            kwargs = {
                "where": {
                    "uploadedAt": {"lt": cutoff}
                },
                "take": chunk_size,
                "order": [{"id": "asc"}]
            }
            if last_id:
                kwargs["cursor"] = {"id": last_id}
                kwargs["skip"] = 1
                
            candidates = await db.uploadedfile.find_many(**kwargs)
            if not candidates:
                break
                
            url_to_candidates = {}
            for c in candidates:
                last_id = c.id
                if not c.fileUrl:
                    continue
                # If we updated retentionCheckedAt today, we can skip it to avoid re-evaluating in the same run if somehow repeated
                if c.retentionCheckedAt and c.retentionCheckedAt > now - timedelta(hours=1):
                    continue
                url_to_candidates.setdefault(c.fileUrl, []).append(c)

            if not url_to_candidates:
                total_processed += len(candidates)
                continue

            for file_url, files in url_to_candidates.items():
                total_processed += len(files)
                key = key_from_file_url(file_url)
                if not key:
                    continue

                retained, file_type = await self._check_file_retention(file_url, now, quote_days, delivered_days)
                
                if file_type == "quote":
                    stats["quote_inspected"] += len(files)
                elif file_type == "ordered":
                    stats["ordered_inspected"] += len(files)
                elif file_type == "saved_project":
                    stats["saved_project_skipped"] += len(files)

                if retained:
                    logger.debug(f"File {file_url} is still retained")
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

                # It is eligible for deletion
                if file_type == "quote":
                    stats["quote_eligible"] += len(files)
                elif file_type == "ordered":
                    stats["ordered_eligible"] += len(files)
                # saved projects are never eligible according to current policy
                
                if dry_run:
                    logger.info(f"DRY RUN: would delete storage key {key} and {len(files)} DB rows")
                    stats["storage_deleted"] += 1
                    stats["db_deleted"] += len(files)
                    continue

                # Not dry run: delete from storage
                success = await run_in_threadpool(storage_service.delete, key)
                if not success:
                    logger.warning(f"Storage deletion failed for {key}, not deleting DB rows")
                    stats["errors"] += 1
                    continue
                    
                stats["storage_deleted"] += 1

                # Delete from DB
                all_files_to_delete = await db.uploadedfile.find_many(where={"fileUrl": file_url})
                for f in all_files_to_delete:
                    try:
                        await db.dfmshadowresult.delete_many(where={"uploadedFileId": f.id})
                        await db.uploadedfile.delete(where={"id": f.id})
                        stats["db_deleted"] += 1
                    except Exception as e:
                        logger.error(f"Failed to delete UploadedFile {f.id}: {e}", exc_info=True)
                        stats["errors"] += 1

        return stats

retention_service = RetentionService()
