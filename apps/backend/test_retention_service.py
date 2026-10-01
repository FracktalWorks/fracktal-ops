import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, AsyncMock
from app.services.retention_service import retention_service
from app.services.retention_policy import RetentionPolicy, RetentionDecision

class MockModel:
    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)

class TestRetentionPolicy(unittest.TestCase):
    def setUp(self):
        self.policy = RetentionPolicy()
        self.now = datetime.now(timezone.utc)
        self.quote_days = 35
        self.delivered_days = 21

    def test_active_quote_retained(self):
        quote = MockModel(expiresAt=self.now + timedelta(days=5), createdAt=self.now - timedelta(days=10))
        dec = self.policy.evaluate_quote(quote, self.quote_days, self.now)
        self.assertTrue(dec.retained)
        self.assertEqual(dec.retention_class, "active_quote")

    def test_expired_quote_eligible(self):
        quote = MockModel(expiresAt=self.now - timedelta(days=5), createdAt=self.now - timedelta(days=40))
        dec = self.policy.evaluate_quote(quote, self.quote_days, self.now)
        self.assertFalse(dec.retained)
        self.assertEqual(dec.retention_class, "unreferenced_upload")

    def test_pending_order_retained(self):
        order = MockModel(status="pending", createdAt=self.now - timedelta(days=40))
        dec = self.policy.evaluate_order(order, self.delivered_days, self.quote_days, self.now)
        self.assertTrue(dec.retained)
        self.assertEqual(dec.retention_class, "production_order")

    def test_paid_order_retained(self):
        order = MockModel(status="paid", createdAt=self.now - timedelta(days=40))
        dec = self.policy.evaluate_order(order, self.delivered_days, self.quote_days, self.now)
        self.assertTrue(dec.retained)

    def test_in_production_order_retained(self):
        order = MockModel(status="in_production", createdAt=self.now - timedelta(days=40))
        dec = self.policy.evaluate_order(order, self.delivered_days, self.quote_days, self.now)
        self.assertTrue(dec.retained)

    def test_delivered_order_inside_window(self):
        order = MockModel(status="delivered", deliveredAt=self.now - timedelta(days=10))
        dec = self.policy.evaluate_order(order, self.delivered_days, self.quote_days, self.now)
        self.assertTrue(dec.retained)
        self.assertEqual(dec.retention_class, "delivered_order")

    def test_delivered_order_outside_window(self):
        order = MockModel(status="delivered", deliveredAt=self.now - timedelta(days=22))
        dec = self.policy.evaluate_order(order, self.delivered_days, self.quote_days, self.now)
        self.assertFalse(dec.retained)
        self.assertEqual(dec.retention_class, "delivered_order")

    def test_cancelled_order_inside_quote_window(self):
        order = MockModel(status="cancelled", createdAt=self.now - timedelta(days=10))
        dec = self.policy.evaluate_order(order, self.delivered_days, self.quote_days, self.now)
        self.assertTrue(dec.retained)

    def test_cancelled_order_outside_quote_window(self):
        order = MockModel(status="cancelled", createdAt=self.now - timedelta(days=40))
        dec = self.policy.evaluate_order(order, self.delivered_days, self.quote_days, self.now)
        self.assertFalse(dec.retained)

    def test_refunded_order_outside_quote_window(self):
        order = MockModel(status="refunded", createdAt=self.now - timedelta(days=40))
        dec = self.policy.evaluate_order(order, self.delivered_days, self.quote_days, self.now)
        self.assertFalse(dec.retained)

    def test_active_project_retained(self):
        project = MockModel(updatedAt=self.now - timedelta(days=10))
        dec = self.policy.evaluate_project(project, self.quote_days, self.now)
        self.assertTrue(dec.retained)
        self.assertEqual(dec.retention_class, "active_project")

    def test_abandoned_project_eligible(self):
        project = MockModel(updatedAt=self.now - timedelta(days=40))
        dec = self.policy.evaluate_project(project, self.quote_days, self.now)
        self.assertFalse(dec.retained)
        self.assertEqual(dec.retention_class, "abandoned_project")


class TestRetentionService(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.patcher_db = patch("app.services.retention_service.db")
        self.mock_db = self.patcher_db.start()
        self.mock_db.uploadedfile.find_many = AsyncMock(return_value=[])
        self.mock_db.uploadedfile.update = AsyncMock()
        self.mock_db.uploadedfile.delete = AsyncMock()
        self.mock_db.quotelineitem.find_many = AsyncMock(return_value=[])
        self.mock_db.orderitem.find_many = AsyncMock(return_value=[])
        self.mock_db.projectitem.find_many = AsyncMock(return_value=[])
        self.mock_db.project.find_many = AsyncMock(return_value=[])
        self.mock_db.order.find_many = AsyncMock(return_value=[])
        self.mock_db.dfmshadowresult.delete_many = AsyncMock()
        
        self.patcher_storage = patch("app.services.retention_service.storage_service")
        self.mock_storage = self.patcher_storage.start()
        self.mock_storage.delete.return_value = True
        self.mock_storage.exists.return_value = False
        
        self.patcher_settings = patch("app.services.retention_policy.get_app_setting")
        self.mock_settings = self.patcher_settings.start()
        async def mock_get_setting(key, default, description=None):
            if key == "quote_retention_days":
                return "35"
            if key == "delivered_order_retention_days":
                return "365"
            return default
        self.mock_settings.side_effect = mock_get_setting
        
        self.now = datetime.now(timezone.utc)

    async def asyncTearDown(self):
        self.patcher_db.stop()
        self.patcher_storage.stop()
        self.patcher_settings.stop()

    async def test_old_unreferenced_file_is_deleted(self):
        old_date = self.now - timedelta(days=40)
        file_id = str(uuid.uuid4())
        mock_file = MockModel(
            id=file_id,
            fileUrl="https://host/api/files/quote/sha256.stl",
            uploadedAt=old_date
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file], # candidates
        ]
        
        res = await retention_service.cleanup_unreferenced_files()
        
        self.assertEqual(res["processed"], 1)
        self.assertEqual(res["deleted_objects"], 1)
        self.assertEqual(res["deleted_rows"], 1)
        
        self.mock_storage.delete.assert_any_call("quote/sha256.stl")
        self.mock_storage.delete.assert_any_call("order/sha256.stl")
        self.mock_db.uploadedfile.delete.assert_called_once_with(where={"id": file_id})

    async def test_recent_file_is_retained(self):
        recent_date = self.now - timedelta(days=10)
        file_id = str(uuid.uuid4())
        mock_file = MockModel(
            id=file_id,
            fileUrl="https://host/api/files/quote/sha256_recent.stl",
            uploadedAt=recent_date
        )
        self.mock_db.uploadedfile.find_many.return_value = [mock_file]
        
        res = await retention_service.cleanup_unreferenced_files()
        self.assertEqual(res["retained"], 1)
        self.assertEqual(res["deleted_objects"], 0)
        self.mock_storage.delete.assert_not_called()
        self.mock_db.uploadedfile.update.assert_called_once() # touched

    async def test_multiple_rows_one_protected_retains_all(self):
        old_date = self.now - timedelta(days=40)
        f1 = MockModel(id="f1", fileUrl="https://host/api/files/quote/sha256.stl", uploadedAt=old_date)
        f2 = MockModel(id="f2", fileUrl="https://host/api/files/quote/sha256.stl", uploadedAt=old_date)
        
        self.mock_db.uploadedfile.find_many.return_value = [f1, f2]
        
        # Suppose f1 is referenced by an active quote
        active_quote = MockModel(id="q1", uploadedFileId="f1", expiresAt=self.now + timedelta(days=5))
        self.mock_db.quotelineitem.find_many.side_effect = lambda where: [active_quote] if where.get("uploadedFileId") else []
        
        res = await retention_service.cleanup_unreferenced_files()
        self.assertEqual(res["retained"], 1) # one group
        self.assertEqual(res["deleted_objects"], 0)
        self.assertEqual(res["deleted_rows"], 0)

    async def test_storage_deletion_failure_prevents_db_deletion(self):
        self.mock_storage.delete.return_value = False
        self.mock_storage.exists.return_value = True # Not missing, it's a real failure
        
        old_date = self.now - timedelta(days=40)
        f1 = MockModel(id="f1", fileUrl="https://host/api/files/quote/sha256.stl", uploadedAt=old_date)
        self.mock_db.uploadedfile.find_many.return_value = [f1]
        
        res = await retention_service.cleanup_unreferenced_files()
        self.assertEqual(res["failed_storage_deletes"], 1)
        self.assertEqual(res["deleted_rows"], 0)
        self.mock_db.uploadedfile.delete.assert_not_called()

    async def test_missing_storage_is_idempotent(self):
        self.mock_storage.delete.return_value = True
        
        old_date = self.now - timedelta(days=40)
        f1 = MockModel(id="f1", fileUrl="https://host/api/files/quote/sha256.stl", uploadedAt=old_date)
        self.mock_db.uploadedfile.find_many.return_value = [f1]
        
        res = await retention_service.cleanup_unreferenced_files()
        # It's treated as success
        self.assertEqual(res["deleted_objects"], 1)
        self.assertEqual(res["deleted_rows"], 1)
        self.mock_db.uploadedfile.delete.assert_called_once()

    async def test_db_deletion_failure_reported(self):
        self.mock_db.uploadedfile.delete.side_effect = Exception("DB Error")
        
        old_date = self.now - timedelta(days=40)
        f1 = MockModel(id="f1", fileUrl="https://host/api/files/quote/sha256.stl", uploadedAt=old_date)
        self.mock_db.uploadedfile.find_many.return_value = [f1]
        
        res = await retention_service.cleanup_unreferenced_files()
        self.assertEqual(res["deleted_objects"], 1)
        self.assertEqual(res["failed_database_deletes"], 1)

    async def test_legacy_flat_key_unclassified(self):
        old_date = self.now - timedelta(days=40)
        f1 = MockModel(id="f1", fileUrl="https://host/api/files/uuid.stl", uploadedAt=old_date)
        self.mock_db.uploadedfile.find_many.return_value = [f1]
        
        res = await retention_service.cleanup_unreferenced_files()
        self.assertEqual(res["legacy_unclassified"], 1)
        # Should still be deleted if totally unreferenced
        self.assertEqual(res["deleted_objects"], 1)

    async def test_dry_run_performs_no_writes(self):
        old_date = self.now - timedelta(days=40)
        f1 = MockModel(id="f1", fileUrl="https://host/api/files/quote/sha256.stl", uploadedAt=old_date)
        self.mock_db.uploadedfile.find_many.return_value = [f1]
        
        res = await retention_service.cleanup_unreferenced_files(dry_run=True)
        self.assertEqual(res["dry_run"], True)
        self.assertEqual(res["deleted_objects"], 1) # reported as deleted
        
        self.mock_storage.delete.assert_not_called()
        self.mock_db.uploadedfile.delete.assert_not_called()

    async def test_invalid_settings_fallback_safely(self):
        self.patcher_settings.stop()
        with patch("app.services.retention_policy.get_app_setting", AsyncMock(return_value="abc")):
            old_date = self.now - timedelta(days=40)
            f1 = MockModel(id="f1", fileUrl="https://host/api/files/quote/sha256.stl", uploadedAt=old_date)
            self.mock_db.uploadedfile.find_many.return_value = [f1]
            
            res = await retention_service.cleanup_unreferenced_files()
            self.assertEqual(res["processed"], 1)
            # Should have fallen back to 35/21, so a 40 day old file gets deleted
            self.assertEqual(res["deleted_objects"], 1)
        self.patcher_settings.start()

    async def test_pagination_regression_150_retained_then_1_expired(self):
        # 150 retained rows appear before one expired row
        old_date = self.now - timedelta(days=40)
        retained_files = [MockModel(id=f"r{i:03d}", fileUrl=f"https://host/api/files/quote/r{i}.stl", uploadedAt=old_date) for i in range(150)]
        expired_file = MockModel(id="z_e1", fileUrl="https://host/api/files/quote/e1.stl", uploadedAt=old_date)
        
        # We need a side_effect for find_many to simulate pagination.
        # But we also need to simulate retentionCheckedAt updates.
        db_state = retained_files + [expired_file]
        for f in db_state:
            f.retentionCheckedAt = None
            
        async def mock_find_many(*args, **kwargs):
            # Sort by retentionCheckedAt (nulls first), then uploadedAt, then id
            # Since all have same uploadedAt, we just sort by retentionCheckedAt (nulls first) then id
            def sort_key(x):
                return (0 if x.retentionCheckedAt is None else 1, x.retentionCheckedAt or self.now, x.id)
            sorted_db = sorted(db_state, key=sort_key)
            # Apply where clause (all match since uploadedAt is old)
            # apply take=100
            limit = kwargs.get("take", 100)
            return sorted_db[:limit]
            
        self.mock_db.uploadedfile.find_many.side_effect = mock_find_many
        
        # When uploadedfile.update is called to set retentionCheckedAt
        async def mock_update(*args, **kwargs):
            file_id = kwargs["where"]["id"]
            data = kwargs["data"]
            for f in db_state:
                if f.id == file_id:
                    f.retentionCheckedAt = data["retentionCheckedAt"]
                    # Do not mutate uploadedAt
                    break
                    
        self.mock_db.uploadedfile.update.side_effect = mock_update
        
        # Mock active projects for retained files so they stay retained
        async def mock_projectitem_find_many(*args, **kwargs):
            fileUrl = kwargs["where"]["fileUrl"]
            if fileUrl.startswith("https://host/api/files/quote/r"):
                return [MockModel(projectId="p1")]
            return []
        self.mock_db.projectitem.find_many.side_effect = mock_projectitem_find_many
        
        self.mock_db.project.find_many.return_value = [MockModel(updatedAt=self.now)]
        
        # Run 1: Should process 100 retained files
        res1 = await retention_service.cleanup_unreferenced_files(batch_limit=100)
        self.assertEqual(res1["processed"], 100)
        self.assertEqual(res1["retained"], 100)
        self.assertEqual(res1["deleted_objects"], 0)
        
        # Run 2: Should process remaining 50 retained + 1 expired + 49 already checked retained
        res2 = await retention_service.cleanup_unreferenced_files(batch_limit=100)
        # It processes 100 total. 50 new retained + 1 expired = 51. 
        # Then it processes 49 previously checked retained files again!
        self.assertEqual(res2["deleted_objects"], 1)
        self.assertEqual(res2["retained"], 99)

