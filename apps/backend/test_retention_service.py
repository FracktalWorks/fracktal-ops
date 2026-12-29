"""The retention job (app/services/retention_service.py), over an in-memory
fake of the tables it reads: every query is filtered the way Prisma would,
so a test sets up rows, not the order of calls. No DB, no storage."""

import os
import subprocess
import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.retention_service import retention_service

HOST_A = "https://fracktal-backend-abc123-el.a.run.app"
HOST_B = "https://fracktal-backend-482034.asia-south1.run.app"


def _op_ok(val, op, arg):
    if op == "lt":
        return val is not None and val < arg
    if op == "gt":
        return val is not None and val > arg
    if op == "in":
        return val in arg
    if op == "not_in":
        return val not in arg
    if op == "contains":
        return isinstance(val, str) and arg in val
    if op == "endswith":
        return isinstance(val, str) and val.endswith(arg)
    if op == "equals":
        return val == arg
    raise AssertionError(f"fake DB does not know the '{op}' filter")


def _matches(row, where):
    """The subset of Prisma `where` the retention job uses."""
    for k, v in (where or {}).items():
        if k == "OR":
            if not any(_matches(row, c) for c in v):
                return False
        elif k == "AND":
            if not all(_matches(row, c) for c in v):
                return False
        else:
            val = getattr(row, k, None)
            if isinstance(v, dict):
                if not all(_op_ok(val, op, arg) for op, arg in v.items()):
                    return False
            elif val != v:
                return False
    return True


class FakeTable:
    def __init__(self):
        self.rows = []
        self.update = AsyncMock(side_effect=self._update)
        self.delete = AsyncMock(side_effect=self._delete)
        self.delete_many = AsyncMock(side_effect=self._delete_many)
        self.find_many = AsyncMock(side_effect=self._find_many)
        self.find_unique = AsyncMock(side_effect=self._find_unique)
        self.create = AsyncMock(side_effect=self._create)

    async def _create(self, data):
        row = Row(id=str(uuid.uuid4()), createdAt=datetime.now(timezone.utc), **data)
        self.rows.append(row)
        return row

    async def _find_unique(self, where, include=None):
        return next((r for r in self.rows if _matches(r, where)), None)

    async def _find_many(self, where=None, take=None, order=None, include=None):
        hits = [r for r in self.rows if _matches(r, where)]
        if take is not None:
            # retentionCheckedAt asc NULLS FIRST, then uploadedAt, then id.
            far = datetime.max.replace(tzinfo=timezone.utc)
            hits = sorted(hits, key=lambda r: (r.retentionCheckedAt is not None,
                                               r.retentionCheckedAt or far, r.uploadedAt, r.id))[:take]
        return hits

    async def _update(self, where, data):
        for r in self.rows:
            if _matches(r, where):
                for k, v in data.items():
                    setattr(r, k, v)
                return r
        return None

    async def _delete(self, where):
        row = next((r for r in self.rows if _matches(r, where)), None)
        if row is not None:
            self.rows.remove(row)
        return row

    async def _delete_many(self, where):
        before = len(self.rows)
        self.rows = [r for r in self.rows if not _matches(r, where)]
        return before - len(self.rows)


class FakeDB:
    TABLES = ("uploadedfile", "quotelineitem", "orderitem", "projectitem", "order", "activitylog",
              "dfmshadowresult")

    def __init__(self):
        for t in self.TABLES:
            setattr(self, t, FakeTable())


class Row:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


NOW = datetime.now(timezone.utc)


def ago(days):
    return NOW - timedelta(days=days)


def url(key, host=HOST_A):
    return f"{host}/api/files/{key}"


class FakeStorage:
    """The bucket: key -> version. A touch (customTime patch) bumps the
    version, as it bumps a GCS object's metageneration."""

    def __init__(self):
        self.objects = {}
        self.deleted = []
        self.fail_deletes = False
        self.before_delete = None  # runs once, just before the first delete
        self.touch = MagicMock(side_effect=self._touch)
        self.delete = MagicMock(side_effect=self._delete)
        self.object_version = MagicMock(side_effect=lambda k: self.objects.get(k))
        self.delete_if_unchanged = MagicMock(side_effect=self._delete_if_unchanged)

    def put(self, key):
        self.objects.setdefault(key, "1")

    def _touch(self, key):
        if key not in self.objects:
            return False
        self.objects[key] = str(int(self.objects[key]) + 1)
        return True

    def _hook(self):
        hook, self.before_delete = self.before_delete, None
        if hook:
            hook()

    def _remove(self, key):
        if key in self.objects:
            del self.objects[key]
            self.deleted.append(key)

    def _delete(self, key):
        self._hook()
        if self.fail_deletes:
            return False
        self._remove(key)
        return True

    def _delete_if_unchanged(self, key, version):
        self._hook()
        if self.fail_deletes:
            return "failed"
        if self.objects.get(key) != version:
            return "changed"
        self._remove(key)
        return "deleted"


class RetentionTestCase(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.db = FakeDB()
        self.storage = FakeStorage()
        patches = [
            patch("app.services.retention_service.db", self.db),
            patch("app.services.retention_service.storage_service", self.storage),
            patch("app.services.retention_service.get_app_setting",
                  AsyncMock(side_effect=lambda key, default, description=None: default)),
            patch("app.services.order_drafts.close_expired_drafts", AsyncMock(return_value=[])),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    # -- rows -------------------------------------------------------------

    def upload(self, key, days_old, host=HOST_A, checked=None, id=None):
        row = Row(id=id or str(uuid.uuid4()), fileUrl=url(key, host), uploadedAt=ago(days_old),
                  geometryHash=key.rsplit("/", 1)[-1].split(".")[0], retentionCheckedAt=checked)
        self.db.uploadedfile.rows.append(row)
        self.storage.put(key)
        return row

    def quote(self, folder_path, days_old, expires_in_days=None, order_id=None, uploaded_file_id=None,
              geometry_hash=None):
        row = Row(id=str(uuid.uuid4()), folderPath=folder_path, createdAt=ago(days_old),
                  expiresAt=(NOW + timedelta(days=expires_in_days)) if expires_in_days is not None else ago(days_old - 30),
                  orderId=order_id, uploadedFileId=uploaded_file_id, geometryHash=geometry_hash)
        self.db.quotelineitem.rows.append(row)
        return row

    def order(self, status, updated_days, delivered_days=None, created_days=None):
        row = Row(id=str(uuid.uuid4()), status=status, updatedAt=ago(updated_days),
                  deliveredAt=ago(delivered_days) if delivered_days is not None else None,
                  createdAt=ago(created_days if created_days is not None else updated_days))
        self.db.order.rows.append(row)
        return row

    def order_item(self, order, folder_path, uploaded_file_id=None, quote_line_id=None):
        row = Row(id=str(uuid.uuid4()), orderId=order.id, folderPath=folder_path, createdAt=order.createdAt,
                  uploadedFileId=uploaded_file_id, quoteLineId=quote_line_id)
        self.db.orderitem.rows.append(row)
        return row

    def activity(self, order, action, days_ago, **details):
        self.db.activitylog.rows.append(Row(id=str(uuid.uuid4()), orderId=order.id, action=action,
                                            createdAt=ago(days_ago), details=details))

    def project_item(self, file_url, project_updated_days):
        row = Row(id=str(uuid.uuid4()), fileUrl=file_url, createdAt=ago(400),
                  project=Row(updatedAt=ago(project_updated_days)))
        self.db.projectitem.rows.append(row)
        return row

    async def run_job(self, **kw):
        kw.setdefault("batch_limit", 1000)
        return await retention_service.cleanup_unreferenced_files(**kw)

    def assertKept(self, *uploads):
        self.assertEqual(self.storage.deleted, [])
        for u in uploads:
            self.assertIn(u, self.db.uploadedfile.rows)

    def assertDeleted(self, *uploads):
        for u in uploads:
            self.assertNotIn(u, self.db.uploadedfile.rows)


class TestBasics(RetentionTestCase):

    async def test_old_unreferenced_file_is_deleted(self):
        f = self.upload("quote/sha256.stl", days_old=40)
        res = await self.run_job(batch_limit=10)
        self.assertEqual((res["quote_inspected"], res["quote_eligible"], res["db_deleted"]), (1, 1, 1))
        self.assertEqual(self.storage.deleted, ["quote/sha256.stl"])
        self.assertDeleted(f)

    async def test_recent_file_is_never_a_candidate(self):
        f = self.upload("quote/recent.stl", days_old=10)
        res = await self.run_job()
        self.assertEqual(res["quote_inspected"], 0)
        self.assertKept(f)

    async def test_file_referenced_by_an_unexpired_quote_is_retained(self):
        f = self.upload("quote/active.stl", days_old=40)
        self.quote(f.fileUrl, days_old=40, expires_in_days=5)
        res = await self.run_job()
        self.assertEqual((res["quote_inspected"], res["quote_eligible"]), (1, 0))
        self.assertKept(f)
        self.storage.touch.assert_called_once_with("quote/active.stl")
        self.assertEqual(f.retentionCheckedAt.date(), NOW.date())

    async def test_storage_deletion_failure_prevents_db_deletion(self):
        self.storage.fail_deletes = True
        f = self.upload("quote/fail.stl", days_old=40)
        res = await self.run_job()
        self.assertEqual((res["errors"], res["db_deleted"]), (1, 0))
        self.assertIn(f, self.db.uploadedfile.rows)

    async def test_a_reference_lookup_failure_keeps_the_whole_chunk(self):
        f = self.upload("quote/x.stl", days_old=40)
        self.db.orderitem.find_many.side_effect = RuntimeError("connection reset")
        res = await self.run_job()
        self.assertEqual(res["errors"], 1)
        self.assertKept(f)

    async def test_a_deletion_is_recorded_by_content_name_and_a_kept_file_is_not(self):
        # The file proxy shows the retention message only when this row exists.
        self.upload("quote/gone-rec.stl", days_old=40, host=HOST_B)
        kept = self.upload("quote/kept-rec.stl", days_old=40)
        self.quote(kept.fileUrl, days_old=40, expires_in_days=5)

        await self.run_job()

        logs = [r for r in self.db.activitylog.rows if r.action == "file_deleted_retention"]
        self.assertEqual([r.details.data for r in logs], [{"contentName": "gone-rec.stl"}])

    async def test_dry_run_deletes_nothing(self):
        f = self.upload("quote/dry.stl", days_old=40)
        res = await self.run_job(dry_run=True)
        self.assertEqual((res["quote_eligible"], res["storage_deleted"]), (1, 1))
        self.assertKept(f)


class TestKeysNotUrls(RetentionTestCase):
    """The backend answers on two Cloud Run hostnames (and later a custom
    domain): a link written through another host is the same file."""

    async def test_a_quote_line_linked_through_another_host_keeps_the_file(self):
        f = self.upload("quote/abc.stl", days_old=40, host=HOST_A)
        self.quote(url("quote/abc.stl", HOST_B), days_old=3, expires_in_days=27)
        await self.run_job()
        self.assertKept(f)

    async def test_a_new_upload_of_the_same_file_through_another_host_keeps_it(self):
        # store_deduped hands the second customer the same quote/<sha> object.
        old = self.upload("quote/dup.stl", days_old=40, host=HOST_A)
        new = self.upload("quote/dup.stl", days_old=2, host=HOST_B)
        await self.run_job()
        self.assertKept(old, new)

    async def test_an_open_order_linked_through_another_host_keeps_the_file(self):
        f = self.upload("quote/ordered.stl", days_old=200, host=HOST_A)
        o = self.order("in_production", updated_days=150)
        self.order_item(o, url("quote/ordered.stl", HOST_B))
        res = await self.run_job()
        self.assertEqual(res["ordered_inspected"], 1)
        self.assertKept(f)

    async def test_a_link_to_the_promoted_order_copy_is_the_same_file(self):
        f = self.upload("quote/promoted.stl", days_old=200)
        o = self.order("shipped", updated_days=100)
        self.order_item(o, url("order/promoted.stl", HOST_B))
        await self.run_job()
        self.assertKept(f)
        self.storage.touch.assert_any_call("order/promoted.stl")

    async def test_a_relative_project_link_keeps_the_file(self):
        f = self.upload("quote/proj-rel.stl", days_old=200)
        self.project_item("/api/files/quote/proj-rel.stl", project_updated_days=5)
        await self.run_job()
        self.assertKept(f)

    async def test_a_similar_name_is_not_the_same_file(self):
        f = self.upload("quote/abc.stl", days_old=40)
        self.quote(url("quote/xabc.stl"), days_old=1, expires_in_days=29)
        await self.run_job()
        self.assertDeleted(f)

    async def test_deleting_a_file_removes_its_rows_under_every_host(self):
        a = self.upload("quote/gone.stl", days_old=50, host=HOST_A)
        b = self.upload("quote/gone.stl", days_old=45, host=HOST_B)
        res = await self.run_job()
        self.assertEqual(self.storage.deleted, ["quote/gone.stl"])
        self.assertEqual(res["db_deleted"], 2)
        self.assertDeleted(a, b)


class TestReviewItems(RetentionTestCase):

    async def test_a_review_item_part_is_kept_while_its_order_is_open(self):
        # No quote line, no uploadedFileId: only the link the client sent.
        f = self.upload("quote/big.stl", days_old=120, host=HOST_A)
        o = self.order("model_confirmed", updated_days=100)
        self.order_item(o, url("quote/big.stl", HOST_B))
        await self.run_job()
        self.assertKept(f)
        self.storage.touch.assert_any_call("quote/big.stl")
        self.storage.touch.assert_any_call("order/big.stl")


class TestOrders(RetentionTestCase):

    async def test_an_open_order_keeps_its_file_whatever_its_age(self):
        f = self.upload("quote/open.stl", days_old=400)
        o = self.order("in_production", updated_days=380)
        self.quote(f.fileUrl, days_old=400, order_id=o.id)
        await self.run_job()
        self.assertKept(f)

    async def _delivered(self, days):
        f = self.upload("quote/delivered.stl", days_old=60)
        self.storage.put("order/delivered.stl")  # promoted at order creation
        o = self.order("delivered", updated_days=days, delivered_days=days, created_days=60)
        self.quote(f.fileUrl, days_old=60, order_id=o.id)
        res = await self.run_job()
        return f, res

    async def test_a_delivered_order_keeps_its_file_at_20_days(self):
        f, res = await self._delivered(20)
        self.assertEqual((res["ordered_inspected"], res["ordered_eligible"]), (1, 0))
        self.assertKept(f)

    async def test_a_delivered_order_file_is_deleted_after_21_days(self):
        f, res = await self._delivered(21.05)
        self.assertEqual(res["ordered_eligible"], 1)
        self.assertIn("quote/delivered.stl", self.storage.deleted)
        self.assertIn("order/delivered.stl", self.storage.deleted)
        self.assertEqual(len(self.storage.deleted), 2)
        self.assertDeleted(f)

    async def _cancelled(self, status="cancelled", updated_days=10, activity=None):
        # The quote and the order are both 60 days old: only the end counts.
        f = self.upload("quote/cancelled.stl", days_old=60)
        o = self.order(status, updated_days=updated_days, created_days=60)
        self.quote(f.fileUrl, days_old=60, order_id=o.id)
        self.order_item(o, f.fileUrl)
        if activity:
            self.activity(o, *activity)
        res = await self.run_job()
        return f, res

    async def test_a_cancelled_order_keeps_its_files_for_35_days_from_cancellation(self):
        f, _ = await self._cancelled(updated_days=10)
        self.assertKept(f)

    async def test_a_refunded_order_counts_from_the_refund(self):
        f, _ = await self._cancelled(status="refunded", updated_days=34)
        self.assertKept(f)

    async def test_the_status_change_log_counts_when_it_is_later_than_updated_at(self):
        f, _ = await self._cancelled(updated_days=50, activity=("status_updated", 5))
        self.assertKept(f)

    async def test_a_closed_draft_counts_from_its_closing(self):
        f, _ = await self._cancelled(updated_days=50, activity=("draft_closed", 5))
        self.assertKept(f)

    async def test_a_cancelled_order_file_is_deleted_35_days_after_cancellation(self):
        f, res = await self._cancelled(updated_days=36, activity=("status_updated", 36))
        self.assertEqual(res["ordered_eligible"], 1)
        self.assertDeleted(f)


class TestReReferencedDuringTheRun(RetentionTestCase):
    """References are read once per chunk of 100, then files are deleted one
    after another. A customer re-uploading the same bytes in between
    (store_deduped touches quote/x and adds an UploadedFile row) must not
    lose the file to the stale snapshot."""

    def _re_upload(self, key):
        def happen():
            self.storage.touch(key)  # the dedupe hit restarts the clock
            self.new_row = self.upload(key, days_old=0, host=HOST_B)
        return happen

    async def test_a_re_upload_just_before_the_delete_keeps_the_file_and_its_rows(self):
        old = self.upload("quote/race.stl", days_old=50)
        self.storage.before_delete = self._re_upload("quote/race.stl")

        res = await self.run_job()

        self.assertIn("quote/race.stl", self.storage.objects)
        self.assertEqual(self.storage.deleted, [])
        self.assertIn(old, self.db.uploadedfile.rows)
        self.assertIn(self.new_row, self.db.uploadedfile.rows)
        self.assertEqual((res["kept_changed"], res["db_deleted"]), (1, 0))

    async def test_a_new_reference_after_the_chunk_snapshot_keeps_the_file(self):
        # Local disk (or any re-reference that leaves the object as it was):
        # only the re-check of this file's references sees it.
        old = self.upload("quote/late.stl", days_old=50)
        gather = self.db.projectitem.find_many.side_effect

        async def snapshot_then_re_upload(**kw):
            rows = await gather(**kw)
            if not getattr(self, "new_row", None):
                self.new_row = self.upload("quote/late.stl", days_old=0, host=HOST_B)
            return rows
        self.db.projectitem.find_many.side_effect = snapshot_then_re_upload

        res = await self.run_job()

        self.assertEqual(self.storage.deleted, [])
        self.assertIn(old, self.db.uploadedfile.rows)
        self.assertEqual(res["kept_changed"], 1)


class TestProjects(RetentionTestCase):

    async def _run_with_project_activity(self, days_since_project_update):
        f = self.upload("quote/proj.stl", days_old=90)
        self.project_item(f.fileUrl, days_since_project_update)
        return f, await self.run_job(batch_limit=10)

    async def test_project_idle_for_more_than_35_days_no_longer_protects_its_file(self):
        """A project protects its files for the same 35-day window as a quote,
        counted from the project's LAST activity."""
        f, res = await self._run_with_project_activity(36)
        self.assertEqual(res["db_deleted"], 1)
        self.assertEqual(self.storage.deleted, ["quote/proj.stl"])

    async def test_recent_project_activity_keeps_an_old_file(self):
        f, res = await self._run_with_project_activity(10)
        self.assertEqual(res["db_deleted"], 0)
        self.assertKept(f)


class TestPaging(RetentionTestCase):

    async def test_pagination_over_retained_files_does_not_mutate_uploaded_at(self):
        for i in range(150):
            f = self.upload(f"quote/retained-{i}.stl", days_old=40, id=f"retained-{i:03d}")
            self.quote(f.fileUrl, days_old=40, expires_in_days=5)
        expired = self.upload("quote/expired.stl", days_old=40, id="expired-1")

        res = await self.run_job(batch_limit=151)

        self.assertEqual((res["quote_inspected"], res["quote_eligible"], res["db_deleted"]), (151, 1, 1))
        self.assertEqual(self.storage.deleted, ["quote/expired.stl"])
        self.assertDeleted(expired)
        for call in self.db.uploadedfile.update.call_args_list:
            self.assertEqual(set(call.kwargs["data"]), {"retentionCheckedAt"}, "uploadedAt must never be mutated")

    # #359 review: with NULLS LAST ordering (Postgres' ASC default), files nobody
    # has checked yet sort behind every retained file: never evaluated, never deleted.
    async def test_a_never_checked_file_is_evaluated_ahead_of_1000_retained_ones(self):
        for i in range(1200):
            f = self.upload(f"quote/r{i}.stl", days_old=60, checked=ago(2), id=f"r-{i:05d}")
            self.quote(f.fileUrl, days_old=60, expires_in_days=5)
        newcomer = self.upload("quote/new.stl", days_old=60, id="z-new")

        stats = await self.run_job(batch_limit=1000)

        self.assertIn("quote/new.stl", self.storage.deleted)
        self.assertDeleted(newcomer)
        self.assertEqual(stats["quote_eligible"], 1)

    async def test_a_dry_run_never_looks_at_the_same_row_twice(self):
        for i in range(250):
            self.upload(f"quote/d{i}.stl", days_old=60, id=f"d-{i:03d}")
        stats = await self.run_job(dry_run=True)
        # Nothing is marked checked in a dry run, yet each row is counted once.
        self.assertEqual((stats["quote_inspected"], stats["quote_eligible"]), (250, 250))
        self.assertEqual(self.storage.deleted, [])


class TestTheJobStartsWithoutTheWebAppsSecrets(unittest.TestCase):

    def test_retention_service_imports_without_jwt_secret_key(self):
        # The Cloud Run Job has DATABASE_URL and GCS_BUCKET, not the web
        # app's JWT_SECRET_KEY: routes/auth.py refuses to import without it.
        env = {k: v for k, v in os.environ.items() if k not in ("JWT_SECRET_KEY", "DATABASE_URL")}
        code = ("import sys, app.services.retention_service; "
                "assert 'app.api.routes.auth' not in sys.modules, 'auth was imported'")
        done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent,
                              env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
