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
            geometryHash="sha256",
            retentionCheckedAt=None
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file], # candidates
            [mock_file], # _is_file_url_retained all_files
            [mock_file], # all_files_to_delete
            []           # end pagination
        ]
        self.mock_db.quotelineitem.find_many.return_value = []
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        self.mock_db.dfmshadowresult.delete_many = AsyncMock()
        self.mock_db.uploadedfile.delete = AsyncMock()
        
        res = await retention_service.cleanup_unreferenced_files(batch_limit=10)
        
        self.assertEqual(res["quote_inspected"], 1)
        self.assertEqual(res["quote_eligible"], 1)
        self.assertEqual(res["db_deleted"], 1)
        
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
            geometryHash="sha256_recent",
            retentionCheckedAt=None
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file], # candidates
            [mock_file], # _is_file_url_retained all_files
            []
        ]
        self.mock_db.quotelineitem.find_many.return_value = []
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        res = await retention_service.cleanup_unreferenced_files(batch_limit=10)
        
        self.assertEqual(res["quote_inspected"], 1)
        self.assertEqual(res["quote_eligible"], 0)
        self.assertEqual(res["db_deleted"], 0)
        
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
            geometryHash="sha256_active",
            retentionCheckedAt=None
        )
        
        active_quote = MockModel(
            id=str(uuid.uuid4()),
            expiresAt=now + timedelta(days=5),
            createdAt=old_date,
            orderId=None
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file], # candidates
            [mock_file], # _is_file_url_retained all_files
            []
        ]
        
        # q_by_folder returns active_quote
        # q_by_hash returns nothing (empty list)
        self.mock_db.quotelineitem.find_many.side_effect = [
            [active_quote],
            []
        ]
        
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        res = await retention_service.cleanup_unreferenced_files(batch_limit=10)
        
        self.assertEqual(res["quote_inspected"], 1)
        self.assertEqual(res["quote_eligible"], 0)
        self.assertEqual(res["db_deleted"], 0)
        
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
            geometryHash="fail",
            retentionCheckedAt=None
        )
        
        self.mock_db.uploadedfile.find_many.side_effect = [
            [mock_file],
            [mock_file],
            []
        ]
        self.mock_db.quotelineitem.find_many.return_value = []
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        self.mock_db.uploadedfile.delete = AsyncMock()
        
        res = await retention_service.cleanup_unreferenced_files(batch_limit=10)
        
        self.assertEqual(res["errors"], 1)
        self.assertEqual(res["db_deleted"], 0)
        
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
            geometryHash="sha256_delivered_young",
            retentionCheckedAt=None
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
            [mock_file],
            []
        ]
        
        self.mock_db.quotelineitem.find_many.side_effect = [
            [active_quote],
            []
        ]
        self.mock_db.order.find_unique.return_value = young_delivered_order
        self.mock_db.orderitem.find_many.return_value = []
        self.mock_db.projectitem.find_many.return_value = []
        
        self.mock_db.uploadedfile.update = AsyncMock()

        res = await retention_service.cleanup_unreferenced_files(batch_limit=10)
        
        self.assertEqual(res["ordered_inspected"], 1)
        self.assertEqual(res["ordered_eligible"], 0)
        self.assertEqual(res["db_deleted"], 0)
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
            geometryHash="sha256_delivered_old",
            retentionCheckedAt=None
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
            [mock_file],
            []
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
        
        res = await retention_service.cleanup_unreferenced_files(batch_limit=10)
        
        self.assertEqual(res["ordered_inspected"], 1)
        self.assertEqual(res["ordered_eligible"], 1)
        self.mock_storage.delete.assert_any_call("quote/sha256_delivered_old.stl")
        self.mock_storage.delete.assert_any_call("order/sha256_delivered_old.stl")
        self.assertEqual(self.mock_storage.delete.call_count, 2)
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
                geometryHash=f"hash-{i}",
                retentionCheckedAt=None
            ))
            
        expired_row = MockModel(
            id="expired-1",
            fileUrl="https://host/api/files/quote/expired.stl",
            uploadedAt=old_date,
            geometryHash="expired-hash",
            retentionCheckedAt=None
        )
        
        all_rows = retained_rows + [expired_row]
        
        async def mock_find_many(**kwargs):
            if "take" in kwargs:
                where = kwargs.get("where", {})
                last_id = None
                
                # Extract last_id from the new OR logic
                or_clause = where.get("OR", [])
                for cond in or_clause:
                    if "AND" in cond:
                        for sub_cond in cond["AND"]:
                            if "id" in sub_cond and "gt" in sub_cond["id"]:
                                last_id = sub_cond["id"]["gt"]
                
                if last_id:
                    try:
                        idx = next(i for i, r in enumerate(all_rows) if r.id == last_id)
                        return all_rows[idx+1:idx+1+kwargs["take"]]
                    except StopIteration:
                        return []
                else:
                    return all_rows[:kwargs["take"]]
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
        
        res1 = await retention_service.cleanup_unreferenced_files(batch_limit=151)
        
        self.assertEqual(res1["quote_inspected"], 151)
        self.assertEqual(res1["quote_eligible"], 1)
        self.assertEqual(res1["db_deleted"], 1)
        
        self.mock_storage.delete.assert_called_once_with("quote/expired.stl")
        self.mock_db.uploadedfile.delete.assert_called_once_with(where={"id": "expired-1"})
        
        for call in self.mock_db.uploadedfile.update.call_args_list:
            update_data = call.kwargs["data"]
            self.assertIn("retentionCheckedAt", update_data)
            self.assertNotIn("uploadedAt", update_data, "uploadedAt must never be mutated")

    async def _run_with_project_activity(self, days_since_project_update):
        """An old upload referenced only by a saved project whose last update
        was `days_since_project_update` days ago."""
        now = datetime.now(timezone.utc)
        file_id = str(uuid.uuid4())
        mock_file = MockModel(id=file_id, fileUrl="https://host/api/files/quote/proj.stl",
                              uploadedAt=now - timedelta(days=90), geometryHash="proj", retentionCheckedAt=None)
        
        async def mock_find_many(**kwargs):
            if "take" in kwargs:
                if getattr(self, "_called_take", False):
                    return []
                self._called_take = True
                return [mock_file]
            return [mock_file]
        self._called_take = False
        self.mock_db.uploadedfile.find_many.side_effect = mock_find_many
        self.mock_db.quotelineitem.find_many.return_value = []
        self.mock_db.orderitem.find_many.return_value = []
        project = MockModel(updatedAt=now - timedelta(days=days_since_project_update))
        self.mock_db.projectitem.find_many.return_value = [
            MockModel(fileUrl=mock_file.fileUrl, createdAt=now - timedelta(days=90), project=project)
        ]
        self.mock_db.dfmshadowresult.delete_many = AsyncMock()
        self.mock_db.uploadedfile.delete = AsyncMock()
        return await retention_service.cleanup_unreferenced_files(batch_limit=10)

    async def test_project_idle_for_more_than_35_days_no_longer_protects_its_file(self):
        """Projects that are old actually DO still protect files from quote-only cleanup if they are saved-project files.
        Wait, policy says: 'Saved-project files must not be deleted by the quote-only cleanup unless the current repository implementation and policy explicitly classify them as eligible. Preserve the agreed behavior from Pavan’s comments and existing tests.'
        Wait! Pavan's comment says:
        'a project protects its files for the same 35-day window as a quote, counted from the project's LAST activity'
        So if it's older than 35 days, it's eligible!
        Let's test this."""
        res = await self._run_with_project_activity(days_since_project_update=36)
        self.assertEqual(res["db_deleted"], 1)
        self.mock_storage.delete.assert_called_once_with("quote/proj.stl")

    async def test_recent_project_activity_keeps_an_old_file(self):
        """The 35 days count from the project's last activity, not the upload."""
        res = await self._run_with_project_activity(days_since_project_update=10)
        self.assertEqual(res["db_deleted"], 0)
        self.mock_storage.delete.assert_not_called()

