"""Delete customer model files nobody needs any more (the retention job).

Run daily by the cleanup script as a Cloud Run Job (docs/GCP-CLOUD-RUN-DEPLOY.md
§10). It imports without JWT_SECRET_KEY: nothing here may import the routes
or auth packages (settings come from services/app_setting_store.py).

Policy (AppSettings, admin-editable):

* ``quote_retention_days`` (default 35): an upload, quote line or saved
  project keeps its file this long after its last activity. A cancelled or
  refunded order keeps its files this long after it was cancelled/refunded.
* ``delivered_order_retention_days`` (default 21, owner decision
  2026-09-28): a delivered order keeps its files this long after delivery.
* Any other order (draft, awaiting payment, in production, shipped, ...)
  keeps its files whatever their age.

This job is the policy. The bucket lifecycle (scripts/gcs/lifecycle.json) is
only a fail-safe behind it, for objects the job never reached: ``quote/``
deleted 90 days after customTime, ``order/`` 365 days after customTime,
``quote/direct/`` (unclaimed direct uploads) at age 2 days. Every file this
job keeps is touched (customTime = now), so the fail-safe never fires on a
file still in use.

Matching references. A stored link is an absolute proxy URL
(``https://<host>/api/files/quote/<sha>.stl``), and the backend answers on
more than one host (two Cloud Run URLs, later a custom domain). The same file
must count as referenced whichever host the link was written through, so
references are compared on the storage key, never the URL string. ``quote/x``
and ``order/x`` are one file (``promote_to_order`` copies one to the other),
so the comparison is on the content name ``x``.

Queries: per chunk of at most 100 candidate files, one query per table with
an OR of ``contains <name>`` clauses, then an exact name comparison in
Python. A substring match can't use the btree indexes, so each is one
sequential scan of that table per chunk -- at most 10 chunks a run, once a
day. A query per file (the obvious alternative) would be up to 1000 scans of
each table.

Races. The references are a snapshot, and a customer can re-upload the same
bytes while the run is deleting (store_deduped touches ``quote/x`` and adds
an UploadedFile row). Two guards: each object's version (GCS
generation:metageneration) is taken BEFORE its references are read and the
delete is conditional on it (``delete_if_unchanged``; a touch bumps the
metageneration, so the delete is a 412 and the file is kept with its rows);
and each file's references are read again just before it is deleted.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.api.core.db import db
from app.services.app_setting_store import get_app_setting
from app.services.storage_service import (
    ORDER_PREFIX,
    QUOTE_PREFIX,
    key_from_file_url,
    order_key_for,
    storage_service,
)

logger = logging.getLogger("uvicorn")

# Orders whose files age out from the moment they ended.
ENDED_STATUSES = ("cancelled", "refunded")
# Activity-log actions that record an order status change (customer.py's
# status endpoint; order_drafts.close_draft for an expired/discarded draft).
STATUS_CHANGE_ACTIONS = ("status_updated", "draft_closed")


# One ActivityLog row per file this job deletes, details exactly
# {"contentName": <name>} (a hash-like file name, no PII). The file proxy
# reads it to tell a policy deletion from a file that went missing.
DELETED_BY_RETENTION_ACTION = "file_deleted_retention"


def _deletion_details(name: str) -> Any:
    from prisma import Json
    return Json({"contentName": name})


async def record_retention_deletion(name: str) -> None:
    await db.activitylog.create(data={"action": DELETED_BY_RETENTION_ACTION, "details": _deletion_details(name)})


async def was_deleted_by_retention(key: str) -> bool:
    """True only if this job recorded deleting the file ``key`` names."""
    name = content_name(key)
    if not name:
        return False
    row = await db.activitylog.find_first(
        where={"action": DELETED_BY_RETENTION_ACTION, "details": {"equals": _deletion_details(name)}}
    )
    return row is not None


def content_name(key: str) -> str:
    """The file a key names, without the quote/ or order/ prefix."""
    for prefix in (QUOTE_PREFIX, ORDER_PREFIX):
        if key.startswith(prefix):
            return key[len(prefix):]
    return key


def ref_name(file_url: Optional[str]) -> str:
    """Content name of a stored link (any host, relative or absolute)."""
    if not file_url:
        return ""
    return content_name(key_from_file_url(file_url))


def _aware(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _status(order: Any) -> str:
    status = getattr(order, "status", "")
    return str(getattr(status, "value", status))


class _Refs:
    """Everything in the database that points at one file (one content name)."""

    def __init__(self) -> None:
        self.uploads: List[Any] = []
        self.quotes: List[Any] = []
        self.order_items: List[Any] = []
        self.project_items: List[Any] = []

    def order_ids(self) -> Set[str]:
        ids = {q.orderId for q in self.quotes if getattr(q, "orderId", None)}
        ids |= {oi.orderId for oi in self.order_items if getattr(oi, "orderId", None)}
        return ids


def _or_contains(field: str, names: Iterable[str]) -> List[dict]:
    return [{field: {"contains": n}} for n in sorted(names)]


class RetentionService:
    async def get_quote_retention_days(self) -> int:
        val = await get_app_setting(
            "quote_retention_days",
            default="35",
            description="Days to keep a model file after its last quote, upload or project activity, "
                        "and after an order is cancelled or refunded. The bucket lifecycle (quote/ 90 days) "
                        "is only a fail-safe behind this.",
        )
        try:
            return int(val)
        except ValueError:
            return 35

    async def get_delivered_order_retention_days(self) -> int:
        val = await get_app_setting(
            "delivered_order_retention_days",
            default="21",
            description="Days to keep an order's model files after it is delivered.",
        )
        try:
            return int(val)
        except ValueError:
            return 21

    # -- gathering references ------------------------------------------------

    async def _gather_refs(self, names: Set[str]) -> Tuple[Dict[str, _Refs], Dict[str, Any], Dict[str, datetime]]:
        """References to each content name, the orders they belong to, and
        when each cancelled/refunded order ended. Raises on a DB error: the
        caller then keeps every file of the chunk."""
        refs: Dict[str, _Refs] = {n: _Refs() for n in names}
        if not names:
            return refs, {}, {}

        file_names: Dict[str, str] = {}
        hash_names: Dict[str, Set[str]] = {}
        for f in await db.uploadedfile.find_many(where={"OR": _or_contains("fileUrl", names)}):
            n = ref_name(getattr(f, "fileUrl", None))
            if n in refs:
                refs[n].uploads.append(f)
                file_names[f.id] = n
                if getattr(f, "geometryHash", None):
                    hash_names.setdefault(f.geometryHash, set()).add(n)

        # Quote lines: by link, by the uploaded-file FK, and (conservatively:
        # it can only keep more) by the geometry hash of the same upload.
        quote_or = _or_contains("folderPath", names)
        if file_names:
            quote_or.append({"uploadedFileId": {"in": list(file_names)}})
        if hash_names:
            quote_or.append({"geometryHash": {"in": list(hash_names)}})
        for q in await db.quotelineitem.find_many(where={"OR": quote_or}):
            hit = {ref_name(getattr(q, "folderPath", None))}
            hit.add(file_names.get(getattr(q, "uploadedFileId", None) or "", ""))
            hit |= hash_names.get(getattr(q, "geometryHash", None) or "", set())
            for n in hit & names:
                refs[n].quotes.append(q)

        item_or = _or_contains("folderPath", names)
        if file_names:
            item_or.append({"uploadedFileId": {"in": list(file_names)}})
        for oi in await db.orderitem.find_many(where={"OR": item_or}):
            hit = {ref_name(getattr(oi, "folderPath", None))}
            hit.add(file_names.get(getattr(oi, "uploadedFileId", None) or "", ""))
            for n in hit & names:
                refs[n].order_items.append(oi)

        for pi in await db.projectitem.find_many(
            where={"OR": _or_contains("fileUrl", names)}, include={"project": True}
        ):
            n = ref_name(getattr(pi, "fileUrl", None))
            if n in refs:
                refs[n].project_items.append(pi)

        order_ids: Set[str] = set()
        for r in refs.values():
            order_ids |= r.order_ids()
        orders: Dict[str, Any] = {}
        if order_ids:
            for o in await db.order.find_many(where={"id": {"in": sorted(order_ids)}}):
                orders[o.id] = o

        ended_at = await self._ended_at([o for o in orders.values() if _status(o) in ENDED_STATUSES])
        return refs, orders, ended_at

    async def _ended_at(self, ended_orders: List[Any]) -> Dict[str, datetime]:
        """When each cancelled/refunded order ended. Orders have no
        status-change timestamp column, so this is the latest of the order's
        updatedAt (Prisma bumps it on the status write) and its newest
        status-change activity-log row (written next to that update, but
        best-effort). Both are at or after the real change, so the window
        can only come out longer, never shorter."""
        if not ended_orders:
            return {}
        result: Dict[str, datetime] = {}
        for o in ended_orders:
            t = _aware(getattr(o, "updatedAt", None))
            if t:
                result[o.id] = t
        logs = await db.activitylog.find_many(
            where={"orderId": {"in": [o.id for o in ended_orders]}, "action": {"in": list(STATUS_CHANGE_ACTIONS)}}
        )
        for log in logs:
            t = _aware(getattr(log, "createdAt", None))
            oid = getattr(log, "orderId", None)
            if t and oid and (oid not in result or t > result[oid]):
                result[oid] = t
        return result

    # -- the decision --------------------------------------------------------

    @staticmethod
    def _decide(refs: _Refs, orders: Dict[str, Any], ended_at: Dict[str, datetime], now: datetime,
                quote_days: int, delivered_days: int) -> Tuple[bool, str]:
        """(retained, file_type); file_type is "ordered", "saved_project" or "quote"."""
        quote_cutoff = now - timedelta(days=quote_days)
        delivered_cutoff = now - timedelta(days=delivered_days)

        order_ids = refs.order_ids()
        if order_ids:
            file_type = "ordered"
        elif refs.project_items:
            file_type = "saved_project"
        else:
            file_type = "quote"

        for f in refs.uploads:
            uploaded = _aware(getattr(f, "uploadedAt", None))
            if uploaded is None or uploaded > quote_cutoff:
                return True, file_type

        for q in refs.quotes:
            expires = _aware(getattr(q, "expiresAt", None))
            if expires and expires > now:
                return True, file_type
            created = _aware(getattr(q, "createdAt", None))
            if created is None or created > quote_cutoff:
                return True, file_type

        for oid in order_ids:
            order = orders.get(oid)
            if order is None:
                return True, file_type  # can't tell: keep
            status = _status(order)
            if status in ENDED_STATUSES:
                # Counted from the cancellation/refund, not from the quote.
                ended = ended_at.get(oid)
                if ended is None or ended > quote_cutoff:
                    return True, file_type
            elif status == "delivered":
                delivered = _aware(getattr(order, "deliveredAt", None)) or _aware(getattr(order, "updatedAt", None))
                if delivered is None or delivered > delivered_cutoff:
                    return True, file_type
            else:
                return True, file_type  # an open order keeps its files

        for pi in refs.project_items:
            project = getattr(pi, "project", None)
            last_activity = _aware(getattr(project, "updatedAt", None)) or _aware(getattr(pi, "createdAt", None))
            if last_activity is None or last_activity > quote_cutoff:
                return True, file_type

        return False, file_type

    # -- the job -------------------------------------------------------------

    @staticmethod
    def _storage_keys(uploads: List[Any], ordered: bool) -> List[str]:
        """Storage objects that hold this file: every key a row links to, and
        the order/ copy for an ordered file."""
        keys: List[str] = []
        for f in uploads:
            k = key_from_file_url(getattr(f, "fileUrl", "") or "")
            if k and k not in keys:
                keys.append(k)
        if ordered:
            for k in list(keys):
                if k.startswith(QUOTE_PREFIX) and order_key_for(k) not in keys:
                    keys.append(order_key_for(k))
        return keys

    @staticmethod
    def _twin_keys(uploads: List[Any]) -> List[str]:
        """Every key a row links to, plus its quote/ <-> order/ twin."""
        keys: List[str] = []
        for f in uploads:
            k = key_from_file_url(getattr(f, "fileUrl", "") or "")
            if not k:
                continue
            twins = [k]
            if k.startswith(QUOTE_PREFIX):
                twins.append(order_key_for(k))
            elif k.startswith(ORDER_PREFIX):
                twins.append(QUOTE_PREFIX + k[len(ORDER_PREFIX):])
            keys.extend(t for t in twins if t not in keys)
        return keys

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
            # Eligible, but re-referenced while this run was deleting: kept.
            "kept_changed": 0,
        }

        # Drafts whose prices expired close first (#574): an open draft keeps
        # its files forever; a closed one is cancelled, so its files then age
        # out from today. A dry run only counts them. A failure here never
        # stops file cleanup.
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
        # Files (content names) already decided this run: a later page can
        # hold another row of the same file.
        done_names: Set[str] = set()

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

            # One group per file (content name), whatever host its links use.
            by_name: Dict[str, List[Any]] = {}
            for c in candidates:
                n = ref_name(getattr(c, "fileUrl", None))
                if n and n not in done_names:
                    by_name.setdefault(n, []).append(c)
            if not by_name:
                continue

            # Each object's version BEFORE its references are read: a
            # re-reference after this point (a re-upload touches the object)
            # changes the version, and the delete below then refuses (412).
            versions: Dict[str, Optional[str]] = {}
            if not dry_run:
                for k in sorted({k for files in by_name.values() for k in self._twin_keys(files)}):
                    try:
                        versions[k] = await run_in_threadpool(storage_service.object_version, k)
                    except Exception as e:
                        logger.error(f"Could not read the version of {k}; keeping it: {e}")

            try:
                refs_by_name, orders, ended_at = await self._gather_refs(set(by_name))
            except Exception as e:
                # Can't see the references: keep every file of the chunk.
                logger.error(f"Retention reference lookup failed; keeping {len(by_name)} files: {e}", exc_info=True)
                stats["errors"] += 1
                continue

            for n, files in by_name.items():
                done_names.add(n)
                refs = refs_by_name[n]
                retained, file_type = self._decide(refs, orders, ended_at, now, quote_days, delivered_days)
                stats[f"{file_type}_inspected"] += len(files)

                uploads = refs.uploads or files
                keys = self._storage_keys(uploads, ordered=file_type == "ordered")

                if retained:
                    logger.debug(f"File {n} is still retained")
                    if not dry_run:
                        for k in keys:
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
                stats[f"{file_type}_eligible"] += len(files)

                if dry_run:
                    logger.info(f"DRY RUN: would delete storage keys {', '.join(keys)} and {len(uploads)} DB rows")
                    stats["storage_deleted"] += 1
                    stats["db_deleted"] += len(uploads)
                    continue

                # Second guard: the chunk's references are a snapshot, and
                # deleting a chunk takes time. Look again, for this file only.
                try:
                    fresh, fresh_orders, fresh_ended = await self._gather_refs({n})
                except Exception as e:
                    logger.error(f"Retention re-check of {n} failed; keeping it: {e}", exc_info=True)
                    stats["errors"] += 1
                    continue
                if self._decide(fresh[n], fresh_orders, fresh_ended, now, quote_days, delivered_days)[0]:
                    logger.info(f"File {n} was re-referenced during the run; keeping it")
                    stats["kept_changed"] += 1
                    continue
                uploads = fresh[n].uploads or files
                keys = self._storage_keys(uploads, ordered=file_type == "ordered")

                outcome = "deleted"
                for k in keys:
                    if k not in versions:
                        outcome = "changed"  # no version taken before the snapshot: keep
                    else:
                        outcome = await run_in_threadpool(storage_service.delete_if_unchanged, k, versions[k])
                    if outcome != "deleted":
                        break
                if outcome == "changed":
                    logger.info(f"File {n} changed in storage during the run (re-referenced); keeping its rows")
                    stats["kept_changed"] += 1
                    continue
                if outcome == "failed":
                    logger.warning(f"Storage deletion failed for {n}, not deleting DB rows")
                    stats["errors"] += 1
                    continue

                stats["storage_deleted"] += 1
                # After the delete, so a record never claims a deletion that
                # didn't happen. If it fails, the 404 reads as an unexpected
                # missing file and logs an ERROR: loud, not silent.
                try:
                    await record_retention_deletion(n)
                except Exception as e:
                    logger.error(f"Deleted {n} but could not record it in the activity log: {e}")
                    stats["errors"] += 1

                # Every upload row of this file, under any host: its object is gone.
                for f in uploads:
                    try:
                        await db.dfmshadowresult.delete_many(where={"uploadedFileId": f.id})
                        await db.uploadedfile.delete(where={"id": f.id})
                        stats["db_deleted"] += 1
                    except Exception as e:
                        logger.error(f"Failed to delete UploadedFile {f.id}: {e}", exc_info=True)
                        stats["errors"] += 1

        return stats


retention_service = RetentionService()
