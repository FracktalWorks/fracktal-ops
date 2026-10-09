import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, AsyncMock
from app.services.retention_service import retention_service

class MockModel:
    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)

class TestRetentionService(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        # We will patch 'db' inside the retention_service
        self.patcher_db = patch("app.services.retention_service.db")
        self.mock_db = self.patcher_db.start()
        self.mock_db.uploadedfile.find_many = AsyncMock()
        self.mock_db.uploadedfile.update = AsyncMock()
        self.mock_db.quotelineitem.find_many = AsyncMock()
        self.mock_db.orderitem.find_many = AsyncMock()
        self.mock_db.projectitem.find_many = AsyncMock()
        self.mock_db.order.find_unique = AsyncMock()
        self.mock_db.project.find_unique = AsyncMock()
        
        self.patcher_storage = patch("app.services.retention_service.storage_service")
        self.mock_storage = self.patcher_storage.start()
        self.mock_storage.delete.return_value = True
        
        self.patcher_settings = patch("app.services.retention_service.get_app_setting")
        self.mock_settings = self.patcher_settings.start()
        async def mock_get_setting(key, default, description=None):
            return default
        self.mock_settings.side_effect = mock_get_setting

    async def asyncTearDown(self):
        self.patcher_db.stop()
        self.patcher_storage.stop()
        self.patcher_settings.stop()

    async def test_old_unreferenced_file_is_deleted(self):
        now = datetime.now(timezone.utc)
        old_date = now - timedelta(days=40)
        
        file_id = str(uuid.uuid4())
        mock_file = MockModel(
            id=file_id,
            fileUrl="https://host/api/files/quote/sha256.stl",
            uploadedAt=old_date,
            geometryHash="sha256"
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file], # candidates
            [mock_file], # _is_file_url_retained all_files
            [mock_file]  # all_files_to_delete
        ]
        self.mock_db.quotelineitem.find_many.return_value = []
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        self.mock_db.dfmshadowresult.delete_many = AsyncMock()
        self.mock_db.uploadedfile.delete = AsyncMock()
        
        res = await retention_service.cleanup_unreferenced_files()
        
        self.assertEqual(res["processed"], 1)
        self.assertEqual(res["deleted"], 1)
        
        self.mock_storage.delete.assert_called_once_with("quote/sha256.stl")
        self.mock_db.uploadedfile.delete.assert_called_once_with(where={"id": file_id})

    async def test_recent_file_is_retained(self):
        now = datetime.now(timezone.utc)
        recent_date = now - timedelta(days=10)
        
        file_id = str(uuid.uuid4())
        mock_file = MockModel(
            id=file_id,
            fileUrl="https://host/api/files/quote/sha256_recent.stl",
            uploadedAt=recent_date,
            geometryHash="sha256_recent"
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file], # candidates (Wait, candidate query shouldn't return this if we mocked properly, but we mock the return to simulate it somehow? No, candidates wouldn't even return it.)
        ]
        
        # If we pretend it returned as candidate (e.g. mock missed the date filter), 
        # _is_file_url_retained should still catch it.
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file], # candidates
            [mock_file]  # _is_file_url_retained all_files
        ]
        self.mock_db.quotelineitem.find_many.return_value = []
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        res = await retention_service.cleanup_unreferenced_files()
        
        self.assertEqual(res["processed"], 1)
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["deleted"], 0)
        
        self.mock_storage.delete.assert_not_called()

    async def test_file_referenced_by_active_quote_is_retained(self):
        now = datetime.now(timezone.utc)
        old_date = now - timedelta(days=40)
        
        file_id = str(uuid.uuid4())
        file_url = "https://host/api/files/quote/sha256_active.stl"
        mock_file = MockModel(
            id=file_id,
            fileUrl=file_url,
            uploadedAt=old_date,
            geometryHash="sha256_active"
        )
        
        active_quote = MockModel(
            id=str(uuid.uuid4()),
            expiresAt=now + timedelta(days=5),
            createdAt=old_date,
            orderId=None
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file], # candidates
            [mock_file]  # _is_file_url_retained all_files
        ]
        
        # q_by_folder returns active_quote
        # q_by_hash returns nothing (empty list)
        self.mock_db.quotelineitem.find_many.side_effect = [
            [active_quote],
            []
        ]
        
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        res = await retention_service.cleanup_unreferenced_files()
        
        self.assertEqual(res["processed"], 1)
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["deleted"], 0)
        
        self.mock_storage.delete.assert_not_called()

    async def test_storage_deletion_failure_prevents_db_deletion(self):
        self.mock_storage.delete.return_value = False
        
        now = datetime.now(timezone.utc)
        old_date = now - timedelta(days=40)
        
        file_id = str(uuid.uuid4())
        mock_file = MockModel(
            id=file_id,
            fileUrl="https://host/api/files/quote/fail.stl",
            uploadedAt=old_date,
            geometryHash="fail"
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file],
            [mock_file]
        ]
        self.mock_db.quotelineitem.find_many.return_value = []
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        self.mock_db.uploadedfile.delete = AsyncMock()
        
        res = await retention_service.cleanup_unreferenced_files()
        
        self.assertEqual(res["processed"], 1)
        self.assertEqual(res["failed"], 1)
        self.assertEqual(res["deleted"], 0)
        
        self.mock_db.uploadedfile.delete.assert_not_called()

    async def test_delivered_order_younger_than_21_days_is_retained(self):
        now = datetime.now(timezone.utc)
        old_date = now - timedelta(days=40)
        
        file_id = str(uuid.uuid4())
        file_url = "https://host/api/files/quote/sha256_delivered_young.stl"
        mock_file = MockModel(
            id=file_id,
            fileUrl=file_url,
            uploadedAt=old_date,
            geometryHash="sha256_delivered_young"
        )
        
        young_delivered_order = MockModel(
            id=str(uuid.uuid4()),
            status="delivered",
            deliveredAt=now - timedelta(days=10),
            updatedAt=now - timedelta(days=10),
            createdAt=old_date
        )
        
        active_quote = MockModel(
            id=str(uuid.uuid4()),
            expiresAt=old_date,
            createdAt=old_date,
            orderId=young_delivered_order.id
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file],
            [mock_file]
        ]
        
        self.mock_db.quotelineitem.find_many.side_effect = [
            [active_quote],
            []
        ]
        self.mock_db.order.find_unique.return_value = young_delivered_order
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        self.mock_db.uploadedfile.update = AsyncMock()

        res = await retention_service.cleanup_unreferenced_files()
        
        self.assertEqual(res["processed"], 1)
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["deleted"], 0)
        self.mock_storage.delete.assert_not_called()
        self.mock_db.uploadedfile.update.assert_called_once()

    async def test_delivered_order_older_than_21_days_is_deleted(self):
        now = datetime.now(timezone.utc)
        old_date = now - timedelta(days=40)
        
        file_id = str(uuid.uuid4())
        file_url = "https://host/api/files/quote/sha256_delivered_old.stl"
        mock_file = MockModel(
            id=file_id,
            fileUrl=file_url,
            uploadedAt=old_date,
            geometryHash="sha256_delivered_old"
        )
        
        old_delivered_order = MockModel(
            id=str(uuid.uuid4()),
            status="delivered",
            deliveredAt=now - timedelta(days=25),
            updatedAt=now - timedelta(days=25),
            createdAt=old_date
        )
        
        active_quote = MockModel(
            id=str(uuid.uuid4()),
            expiresAt=old_date,
            createdAt=old_date,
            orderId=old_delivered_order.id
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file],
            [mock_file],
            [mock_file]
        ]
        
        self.mock_db.quotelineitem.find_many.side_effect = [
            [active_quote],
            []
        ]
        self.mock_db.order.find_unique.return_value = old_delivered_order
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        self.mock_db.dfmshadowresult.delete_many = AsyncMock()
        self.mock_db.uploadedfile.delete = AsyncMock()
        
        res = await retention_service.cleanup_unreferenced_files()
        
        self.assertEqual(res["processed"], 1)
        self.assertEqual(res["deleted"], 1)
        self.assertEqual(res["skipped"], 0)
        self.mock_storage.delete.assert_called_once_with("quote/sha256_delivered_old.stl")
        self.mock_db.uploadedfile.delete.assert_called_once_with(where={"id": file_id})

    async def test_pagination_over_retained_files_does_not_mutate_uploaded_at(self):
        now = datetime.now(timezone.utc)
        old_date = now - timedelta(days=40)
        
        retained_rows = []
        for i in range(150):
            retained_rows.append(MockModel(
                id=f"retained-{i}",
                fileUrl=f"https://host/api/files/quote/retained-{i}.stl",
                uploadedAt=old_date,
                geometryHash=f"hash-{i}"
            ))
            
        expired_row = MockModel(
            id="expired-1",
            fileUrl="https://host/api/files/quote/expired.stl",
            uploadedAt=old_date,
            geometryHash="expired-hash"
        )
        
        all_rows = retained_rows + [expired_row]
        
        async def mock_find_many(**kwargs):
            if "take" in kwargs:
                return all_rows[:100] if not hasattr(self, 'second_run') else all_rows[100:]
            elif "fileUrl" in kwargs.get("where", {}):
                file_url = kwargs["where"]["fileUrl"]
                return [r for r in all_rows if r.fileUrl == file_url]
            return []
            
        self.mock_db.uploadedfile.find_many.side_effect = mock_find_many
        
        async def mock_quote_find_many(**kwargs):
            if "geometryHash" in kwargs.get("where", {}):
                gh = kwargs["where"]["geometryHash"]
                if gh.startswith("hash-"):
                    return [MockModel(
                        id=str(uuid.uuid4()),
                        expiresAt=now + timedelta(days=5),
                        createdAt=old_date,
                        orderId=None
                    )]
            return []
            
        self.mock_db.quotelineitem.find_many.side_effect = mock_quote_find_many
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        self.mock_db.dfmshadowresult.delete_many = AsyncMock()
        self.mock_db.uploadedfile.update = AsyncMock()
        self.mock_db.uploadedfile.delete = AsyncMock()
        self.mock_storage.delete.return_value = True
        
        res1 = await retention_service.cleanup_unreferenced_files(batch_limit=100)
        self.assertEqual(res1["processed"], 100)
        self.assertEqual(res1["skipped"], 100)
        self.assertEqual(res1["deleted"], 0)
        
        for call in self.mock_db.uploadedfile.update.call_args_list:
            update_data = call.kwargs["data"]
            self.assertIn("retentionCheckedAt", update_data)
            self.assertNotIn("uploadedAt", update_data, "uploadedAt must never be mutated")
            
        self.second_run = True
        self.mock_db.uploadedfile.update.reset_mock()
        
        res2 = await retention_service.cleanup_unreferenced_files(batch_limit=100)
        self.assertEqual(res2["processed"], 51)
        self.assertEqual(res2["skipped"], 50)
        self.assertEqual(res2["deleted"], 1)
        
        self.mock_storage.delete.assert_called_once_with("quote/expired.stl")
        self.mock_db.uploadedfile.delete.assert_called_once_with(where={"id": "expired-1"})
        
        for call in self.mock_db.uploadedfile.update.call_args_list:
            update_data = call.kwargs["data"]
            self.assertIn("retentionCheckedAt", update_data)
            self.assertNotIn("uploadedAt", update_data, "uploadedAt must never be mutated")

    async def _run_with_project_activity(self, days_since_project_update):
        """An old upload referenced only by a saved project whose last update
        was `days_since_project_update` days ago (#213, decided 2026-10-05)."""
        now = datetime.now(timezone.utc)
        file_id = str(uuid.uuid4())
        mock_file = MockModel(id=file_id, fileUrl="https://host/api/files/quote/proj.stl",
                              uploadedAt=now - timedelta(days=90), geometryHash="proj")
        self.mock_db.uploadedfile.find_many.side_effect = [[mock_file], [mock_file], [mock_file]]
        self.mock_db.quotelineitem.find_many.return_value = []
        self.mock_db.orderitem.find_many.return_value = []
        project = MockModel(updatedAt=now - timedelta(days=days_since_project_update))
        self.mock_db.projectitem.find_many.return_value = [
            MockModel(fileUrl=mock_file.fileUrl, createdAt=now - timedelta(days=90), project=project)
        ]
        self.mock_db.dfmshadowresult.delete_many = AsyncMock()
        self.mock_db.uploadedfile.delete = AsyncMock()
        return await retention_service.cleanup_unreferenced_files()

    async def test_project_idle_for_more_than_35_days_no_longer_protects_its_file(self):
        """Every upload session creates a project, so 'any project keeps the
        file forever' meant nothing was ever deleted."""
        res = await self._run_with_project_activity(days_since_project_update=36)
        self.assertEqual(res["deleted"], 1)
        self.mock_storage.delete.assert_called_once_with("quote/proj.stl")

    async def test_recent_project_activity_keeps_an_old_file(self):
        """The 35 days count from the project's last activity, not the upload."""
        res = await self._run_with_project_activity(days_since_project_update=10)
        self.assertEqual(res["deleted"], 0)
        self.mock_storage.delete.assert_not_called()
