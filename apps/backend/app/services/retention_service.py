import logging
from datetime import datetime, timedelta, timezone
from typing import List, Any, Tuple
from app.api.core.db import db
from app.services.storage_service import storage_service, key_from_file_url, order_key_for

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
            "saved_project_inspected": 0,
            "saved_project_eligible": 0,
            "storage_deleted": 0,
            "db_deleted": 0,
            "errors": 0,
            "drafts_closed": 0,
        }

        # Drafts whose prices expired close first (#574): an open draft keeps
        # its files forever, a cancelled one lets them age out in this run.
        # A dry run only counts them. A failure here never stops file cleanup.
        try:
            from app.services.order_drafts import close_expired_drafts
            stats["drafts_closed"] = len(await close_expired_drafts(now=now, dry_run=dry_run))
        except Exception as e:
            logger.error(f"Closing expired drafts failed: {e}")

        total_processed = 0
        # Every row looked at in this run, so a page never repeats -- also in a
        # dry run, where nothing is marked checked. No cursor: a cursor on a row
        # this run just deleted (or a NULLS LAST order) silently ends the walk,
        # and never-checked files would never be evaluated (#359 review).
        seen_ids: set = set()

        from starlette.concurrency import run_in_threadpool

        # Daily job: a file checked within the last day waits for the next run.
        checked_before = now - timedelta(days=1)

        while total_processed < batch_limit:
            chunk_size = min(100, batch_limit - total_processed)
            where: dict = {
                "uploadedAt": {"lt": cutoff},
                "OR": [
                    {"retentionCheckedAt": None},
                    {"retentionCheckedAt": {"lt": checked_before}},
                ],
            }
            if seen_ids:
                where["id"] = {"not_in": list(seen_ids)}

            # Never-checked files first, then the longest-unchecked: retained
            # files can't starve newer ones (Postgres sorts NULL last by default).
            candidates = await db.uploadedfile.find_many(
                where=where,
                take=chunk_size,
                order=[
                    {"retentionCheckedAt": {"sort": "asc", "nulls": "first"}},
                    {"uploadedAt": "asc"},
                    {"id": "asc"},
                ],
            )
            if not candidates:
                break
            total_processed += len(candidates)
            seen_ids.update(c.id for c in candidates)

            url_to_candidates = {}
            for c in candidates:
                if c.fileUrl:
                    url_to_candidates.setdefault(c.fileUrl, []).append(c)

            for file_url, files in url_to_candidates.items():
                key = key_from_file_url(file_url)
                if not key:
                    continue

                retained, file_type = await self._check_file_retention(file_url, now, quote_days, delivered_days)
                
                if file_type == "quote":
                    stats["quote_inspected"] += len(files)
                elif file_type == "ordered":
                    stats["ordered_inspected"] += len(files)
                elif file_type == "saved_project":
                    stats["saved_project_inspected"] += len(files)

                if retained:
                    logger.debug(f"File {file_url} is still retained")
                    if not dry_run:
                        touch_keys = [key]
                        if file_type == "ordered" and order_key_for(key) != key:
                            touch_keys.append(order_key_for(key))
                        for k in touch_keys:
                            try:
                                await run_in_threadpool(storage_service.touch, k)
                            except Exception as e:
                                logger.error(f"Failed to touch storage object {k}: {e}")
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
                elif file_type == "saved_project":
                    stats["saved_project_eligible"] += len(files)
                
                if dry_run:
                    msg = f"DRY RUN: would delete storage key {key}"
                    if file_type == "ordered":
                        order_key = order_key_for(key)
                        if order_key != key:
                            msg += f" and {order_key}"
                    msg += f" and {len(files)} DB rows"
                    logger.info(msg)
                    stats["storage_deleted"] += 1
                    stats["db_deleted"] += len(files)
                    continue

                # Not dry run: delete from storage
                success = await run_in_threadpool(storage_service.delete, key)
                if not success:
                    logger.warning(f"Storage deletion failed for {key}, not deleting DB rows")
                    stats["errors"] += 1
                    continue
                    
                if file_type == "ordered":
                    order_key = order_key_for(key)
                    if order_key != key:
                        order_success = await run_in_threadpool(storage_service.delete, order_key)
                        if not order_success:
                            logger.warning(f"Storage deletion failed for order key {order_key}, not deleting DB rows")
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
