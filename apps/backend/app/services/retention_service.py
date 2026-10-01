import logging
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Tuple
from app.api.core.db import db
from app.services.storage_service import storage_service, key_from_file_url
from app.services.retention_policy import RetentionPolicy, RetentionDecision
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger("uvicorn")

class RetentionService:
    def __init__(self):
        self.policy = RetentionPolicy()

    async def evaluate_object_retention(self, file_url: str, uploaded_files: List[Any], now: datetime, quote_days: int, delivered_days: int) -> Tuple[RetentionDecision, Dict[str, Any]]:
        """
        Evaluates whether a storage object (identified by file_url) is still retained.
        Checks all direct UploadedFile FK relations and legacy folderPath references.
        """
        retained = False
        final_decision = RetentionDecision(False, "No valid references found", "unreferenced_upload")
        stats = {"quotes": 0, "orders": 0, "projects": 0}

        # 1. Check UploadedFiles themselves (if one was uploaded recently)
        for f in uploaded_files:
            cutoff = now - timedelta(days=quote_days)
            if hasattr(f, 'uploadedAt') and f.uploadedAt > cutoff:
                eligible_at = f.uploadedAt + timedelta(days=quote_days)
                final_decision = RetentionDecision(True, "File uploaded recently", "recent_upload", eligible_at)
                retained = True
                break

        file_ids = [f.id for f in uploaded_files]

        # 2. Check Quotes
        quotes = []
        if file_ids:
            quotes_by_fk = await db.quotelineitem.find_many(where={"uploadedFileId": {"in": file_ids}})
            quotes.extend(quotes_by_fk)
        quotes_by_folder = await db.quotelineitem.find_many(where={"folderPath": file_url})
        quotes.extend(quotes_by_folder)
        
        # Deduplicate quotes by ID
        unique_quotes = {q.id: q for q in quotes}.values()
        stats["quotes"] = len(unique_quotes)

        if not retained:
            for q in unique_quotes:
                dec = self.policy.evaluate_quote(q, quote_days, now)
                if dec.retained:
                    final_decision = dec
                    retained = True
                    break

        # 3. Check Orders
        orders = []
        if file_ids:
            orders_by_fk = await db.orderitem.find_many(where={"uploadedFileId": {"in": file_ids}})
            orders.extend(orders_by_fk)
        orders_by_folder = await db.orderitem.find_many(where={"folderPath": file_url})
        orders.extend(orders_by_folder)

        unique_order_ids = list({oi.orderId for oi in orders if oi.orderId})
        stats["orders"] = len(unique_order_ids)

        if not retained and unique_order_ids:
            db_orders = await db.order.find_many(where={"id": {"in": unique_order_ids}})
            for o in db_orders:
                dec = self.policy.evaluate_order(o, delivered_days, quote_days, now)
                if dec.retained:
                    final_decision = dec
                    retained = True
                    break

        # 4. Check Projects
        project_items = await db.projectitem.find_many(where={"fileUrl": file_url})
        stats["projects"] = len(project_items)
        if not retained and project_items:
            project_ids = list({pi.projectId for pi in project_items if pi.projectId})
            if project_ids:
                db_projects = await db.project.find_many(where={"id": {"in": project_ids}})
                for p in db_projects:
                    dec = self.policy.evaluate_project(p, quote_days, now)
                    if dec.retained:
                        final_decision = dec
                        retained = True
                        break

        return final_decision, stats

    async def cleanup_unreferenced_files(self, dry_run: bool = False, batch_limit: int = 100) -> dict:
        """
        Finds UploadedFile rows older than quote_retention_days. If they and all other
        references to their storage object are expired, the object is deleted from storage,
        and the DB rows are deleted.
        """
        quote_days = await self.policy.get_quote_retention_days()
        delivered_days = await self.policy.get_delivered_order_retention_days()

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=quote_days)

        candidates = await db.uploadedfile.find_many(
            where={"uploadedAt": {"lt": cutoff}},
            take=batch_limit,
            order=[
                {"retentionCheckedAt": {"sort": "asc", "nulls": "first"}},
                {"uploadedAt": "asc"},
                {"id": "asc"}
            ]
        )

        report = {
            "candidates": len(candidates),
            "processed": 0,
            "retained": 0,
            "deleted_objects": 0,
            "deleted_rows": 0,
            "storage_missing": 0,
            "failed_storage_deletes": 0,
            "failed_database_deletes": 0,
            "legacy_unclassified": 0,
            "dry_run": dry_run,
            "policy_version": self.policy.POLICY_VERSION
        }

        url_to_candidates = {}
        for c in candidates:
            if not c.fileUrl:
                continue
            url_to_candidates.setdefault(c.fileUrl, []).append(c)

        for file_url, files in url_to_candidates.items():
            report["processed"] += 1
            key = key_from_file_url(file_url)
            
            # Check for legacy paths or keys that can't be safely resolved
            if not key or not (key.startswith("quote/") or key.startswith("order/")):
                logger.warning(f"Legacy or unclassified storage key: {file_url}")
                report["legacy_unclassified"] += 1
                if not key:
                    continue

            decision, stats = await self.evaluate_object_retention(file_url, files, now, quote_days, delivered_days)
            
            log_context = {
                "key": key,
                "rows": len(files),
                "quotes": stats["quotes"],
                "orders": stats["orders"],
                "projects": stats["projects"],
                "decision": decision.retained,
                "reason": decision.reason,
                "class": decision.retention_class
            }

            if decision.retained:
                logger.debug(f"Retained {key}", extra=log_context)
                report["retained"] += 1
                if not dry_run:
                    for f in files:
                        try:
                            await db.uploadedfile.update(where={"id": f.id}, data={"retentionCheckedAt": now})
                        except Exception as e:
                            logger.error(f"Failed to touch UploadedFile {f.id}: {e}")
                continue

            # Eligible for deletion
            logger.info(f"{'DRY RUN: ' if dry_run else ''}Deleting {key} and potential order copies", extra=log_context)
            if dry_run:
                report["deleted_objects"] += 1
                report["deleted_rows"] += len(files)
                continue

            keys_to_delete = [key]
            if key.startswith("quote/"):
                keys_to_delete.append("order/" + key[len("quote/"):])
            elif key.startswith("order/"):
                keys_to_delete.append("quote/" + key[len("order/"):])

            storage_failures = 0
            for k in keys_to_delete:
                success = await run_in_threadpool(storage_service.delete, k)
                if not success:
                    logger.warning(f"Storage deletion failed for {k}")
                    storage_failures += 1
                    
            if storage_failures > 0:
                logger.warning(f"Storage deletion failed for {key}, preserving DB rows")
                report["failed_storage_deletes"] += 1
                continue
                
            report["deleted_objects"] += 1

            for f in files:
                try:
                    await db.dfmshadowresult.delete_many(where={"uploadedFileId": f.id})
                    await db.uploadedfile.delete(where={"id": f.id})
                    report["deleted_rows"] += 1
                except Exception as e:
                    logger.error(f"Failed to delete UploadedFile {f.id}: {e}", exc_info=True)
                    report["failed_database_deletes"] += 1

        return report

retention_service = RetentionService()
