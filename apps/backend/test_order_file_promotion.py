"""
Order creation promotes purchased files from quote/<x> to order/<x>.

Why this matters: the GCS lifecycle rule (scripts/gcs/lifecycle.json) deletes
quote/ objects ~35 days after their customTime, so a file that backs a real
order MUST be copied to order/ when the order is created or it would be lost.
app/services/orders.py::create_order_from_quote_lines does that, best-effort:
a storage failure may be logged but must NEVER block or fail the order.

Uses the same injected fake GCS client as test_storage_gcs.py -- no network.
"""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.storage_service import StorageService
from test_storage_gcs import NOW, OLD, FakeGcsClient, sha
from app.services import storage_service as ss

from app.services.orders import create_order_from_quote_lines

CONTENT = b"purchased stl bytes"
KEY = f"quote/{sha(CONTENT)}.stl"
ORDER_KEY = f"order/{sha(CONTENT)}.stl"
FILE_URL = f"https://api.example.com/api/files/{KEY}"


def _quote(geometry_hash=sha(CONTENT), folder_path=FILE_URL, uploaded_file_id=None):
    return MagicMock(
        id=str(uuid.uuid4()), expiresAt=None, dfmScore=None, quantity=1,
        calculatedPrice=100.0, calculatedPricePaise=10000,
        geometryHash=geometry_hash, folderPath=folder_path, configJson={}, color=None,
        material=None, process=None,
        # Concrete str so getattr(quote, "uploadedFileId", None) returns a real
        # value rather than a truthy MagicMock sub-attribute.
        uploadedFileId=uploaded_file_id or str(uuid.uuid4()),
    )


class TestOrderCreationPromotesFiles(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.gcs = FakeGcsClient()
        # A quote-time file 30 days into its life.
        self.gcs.objects[KEY] = {"data": CONTENT, "content_type": "model/stl", "custom_time": OLD}
        self.storage = StorageService(backend="gcs", gcs_bucket="b", gcs_client=self.gcs)
        p = patch.object(ss._GcsProvider, "_now", staticmethod(lambda: NOW))
        p.start()
        self.addCleanup(p.stop)

    def _db(self, quote, uploaded_file):
        mock_db = MagicMock()
        mock_db.quotelineitem.find_unique = AsyncMock(return_value=quote)
        mock_db.orderitem.find_first = AsyncMock(return_value=None)
        mock_db.order.create = AsyncMock(return_value=MagicMock(id="order-1"))
        mock_db.order.update = AsyncMock(return_value=MagicMock(id="order-1", orderNumber="FW-1"))
        mock_db.quotelineitem.update = AsyncMock()
        # find_unique is used by _promote_quote_files' uploadedFileId FK path
        # (added when the old non-deterministic find_first(geometryHash) fallback
        # was replaced -- both lookups must be AsyncMock so they can be awaited).
        mock_db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
        mock_db.uploadedfile.find_first = AsyncMock(return_value=uploaded_file)
        mock_db.uploadedfile.find_many = AsyncMock(return_value=[uploaded_file] if uploaded_file else [])
        mock_db.quotelineitem.find_first = AsyncMock(return_value=None)
        return mock_db

    async def test_order_creation_promotes_the_items_file(self):
        quote = _quote()
        uploaded = MagicMock(originalName="bracket.stl", fileUrl=FILE_URL)

        with patch("app.services.orders.db", self._db(quote, uploaded)), \
             patch("app.services.orders.storage_service", self.storage):
            result = await create_order_from_quote_lines([quote.id])

        self.assertEqual(result["orderId"], "order-1")
        self.assertEqual(self.gcs.objects[ORDER_KEY]["data"], CONTENT)
        self.assertEqual(self.gcs.objects[ORDER_KEY]["custom_time"], NOW)

    async def test_promotion_failure_never_fails_the_order(self):
        quote = _quote()
        uploaded = MagicMock(originalName="bracket.stl", fileUrl=FILE_URL)
        broken = MagicMock()
        broken.promote_to_order.side_effect = RuntimeError("GCS is down")

        with patch("app.services.orders.db", self._db(quote, uploaded)), \
             patch("app.services.orders.storage_service", broken), \
             patch("app.services.orders.logger") as log:
            result = await create_order_from_quote_lines([quote.id])

        self.assertEqual(result["orderId"], "order-1")
        self.assertEqual(result["orderNumber"], "FW-1")
        broken.promote_to_order.assert_called_once_with(KEY)
        log.error.assert_called_once()  # loud (Sentry) but not fatal
        self.assertIn(quote.id, log.error.call_args.args[0])

    async def test_promotion_of_a_file_that_is_already_gone_does_not_fail_the_order(self):
        del self.gcs.objects[KEY]  # nothing to copy and never promoted
        quote = _quote()
        uploaded = MagicMock(originalName="bracket.stl", fileUrl=FILE_URL)

        with patch("app.services.orders.db", self._db(quote, uploaded)), \
             patch("app.services.orders.storage_service", self.storage):
            result = await create_order_from_quote_lines([quote.id])

        self.assertEqual(result["orderId"], "order-1")

    async def test_falls_back_to_folder_path_when_no_uploaded_file_matches_the_hash(self):
        quote = _quote()
        with patch("app.services.orders.db", self._db(quote, None)), \
             patch("app.services.orders.storage_service", self.storage):
            await create_order_from_quote_lines([quote.id])
        self.assertIn(ORDER_KEY, self.gcs.objects)

    async def test_promotes_the_file_the_quote_was_priced_from_not_a_legacy_row_with_the_same_hash(self):
        # After cutover, bytes that already have a legacy <uuid>.stl UploadedFile
        # row are re-uploaded to quote/<sha>.stl. Both rows share geometryHash;
        # find_first(geometryHash) can return the OLD row, whose key has no
        # quote/ prefix -> promote no-ops and quote/<sha> is later deleted by
        # the lifecycle rule. The quote's own folderPath is the exact file.
        legacy = MagicMock(originalName="old.stl", fileUrl="https://api.example.com/api/files/8a5c-legacy.stl")
        quote = _quote()  # folderPath == FILE_URL (quote/<sha>.stl), geometryHash == sha

        with patch("app.services.orders.db", self._db(quote, legacy)), \
             patch("app.services.orders.storage_service", self.storage):
            await create_order_from_quote_lines([quote.id])

        self.assertIn(ORDER_KEY, self.gcs.objects)
        self.assertEqual(self.gcs.objects[ORDER_KEY]["data"], CONTENT)

    async def test_geometry_hash_is_only_the_fallback_when_folder_path_is_empty(self):
        quote = _quote(folder_path=None)
        uploaded = MagicMock(originalName="bracket.stl", fileUrl=FILE_URL)
        with patch("app.services.orders.db", self._db(quote, uploaded)), \
             patch("app.services.orders.storage_service", self.storage):
            await create_order_from_quote_lines([quote.id])
        self.assertIn(ORDER_KEY, self.gcs.objects)

    async def test_empty_folder_path_resolves_by_uploaded_file_id_never_by_hash(self):
        """#207: with no folderPath the file comes from the quote's own
        uploadedFileId FK, never from a geometryHash match (another customer
        can have uploaded identical geometry)."""
        quote = _quote(folder_path=None, uploaded_file_id="file-207")
        uploaded = MagicMock(originalName="bracket.stl", fileUrl=FILE_URL)
        mock_db = self._db(quote, uploaded)
        with patch("app.services.orders.db", mock_db),              patch("app.services.orders.storage_service", self.storage):
            await create_order_from_quote_lines([quote.id])
        self.assertIn(ORDER_KEY, self.gcs.objects)
        mock_db.uploadedfile.find_unique.assert_awaited_with(where={"id": "file-207"})
        for call in mock_db.uploadedfile.find_first.await_args_list:
            self.assertNotIn("geometryHash", str(call))

    async def test_legacy_flat_key_on_gcs_logs_a_warning_instead_of_silently_returning(self):
        legacy_url = "https://api.example.com/api/files/8a5c-legacy.stl"
        quote = _quote(folder_path=legacy_url)
        with patch("app.services.orders.db", self._db(quote, None)), \
             patch("app.services.orders.storage_service", self.storage), \
             patch.object(ss, "logger") as log:
            await create_order_from_quote_lines([quote.id])
        log.warning.assert_called()
        self.assertIn("8a5c-legacy.stl", log.warning.call_args.args[0])

    async def test_legacy_flat_key_is_left_alone(self):
        legacy_url = "https://api.example.com/api/files/8a5c-legacy.stl"
        quote = _quote(folder_path=legacy_url)
        uploaded = MagicMock(originalName="old.stl", fileUrl=legacy_url)
        self.gcs.calls.clear()

        with patch("app.services.orders.db", self._db(quote, uploaded)), \
             patch("app.services.orders.storage_service", self.storage):
            result = await create_order_from_quote_lines([quote.id])

        self.assertEqual(result["orderId"], "order-1")
        self.assertEqual(self.gcs.calls, [])


class TestStaffQuoteCreationTouchesTheFile(unittest.IsolatedAsyncioTestCase):
    """POST /api/quotes/ (staff-built quote) re-references its file: restart the
    retention clock, best-effort -- a storage failure must never fail the request."""

    async def _post(self, touch_side_effect=None):
        from httpx import ASGITransport, AsyncClient
        from main import app
        from app.api.routes.auth import get_current_user

        app.dependency_overrides[get_current_user] = lambda: {"role": "internal", "id": "staff-1"}
        self.addCleanup(app.dependency_overrides.clear)
        created = MagicMock()
        created.__iter__ = lambda self: iter([("id", "ql-1")])  # dict(item) in _serialize_line_item
        with patch("app.api.routes.quotes.db") as mock_db, \
             patch("app.api.routes.quotes.storage_service") as mock_storage, \
             patch("app.api.routes.quotes._serialize_line_item", return_value={"id": "ql-1"}):
            mock_db.quotelineitem.create = AsyncMock(return_value=created)
            if touch_side_effect:
                mock_storage.touch.side_effect = touch_side_effect
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/quotes/", json=[{"folderPath": FILE_URL, "calculatedPrice": 10.0}])
        return res, mock_storage

    async def test_staff_quote_creation_touches_the_key_after_api_files(self):
        res, storage = await self._post()
        self.assertEqual(res.status_code, 201, res.text)
        storage.touch.assert_called_once_with(KEY)

    async def test_touch_failure_never_fails_staff_quote_creation(self):
        res, storage = await self._post(touch_side_effect=RuntimeError("GCS is down"))
        self.assertEqual(res.status_code, 201, res.text)
        storage.touch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
