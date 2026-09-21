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


def _quote(geometry_hash=sha(CONTENT), folder_path=FILE_URL):
    return MagicMock(
        id=str(uuid.uuid4()), expiresAt=None, dfmScore=None, quantity=1,
        calculatedPrice=100.0, calculatedPricePaise=10000,
        geometryHash=geometry_hash, folderPath=folder_path, configJson={}, color=None,
        material=None, process=None,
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
        mock_db.uploadedfile.find_first = AsyncMock(return_value=uploaded_file)
        mock_db.uploadedfile.find_many = AsyncMock(return_value=[uploaded_file] if uploaded_file else [])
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


if __name__ == "__main__":
    unittest.main()
