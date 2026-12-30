"""Stored file sizes on reloaded parts (security review P1, Metorite 1569).

A project or order part rebuilt in the browser has no File, so its size was
0: a 300 MB direct upload got its 3D preview loaded (a full download and
parse) and Calculate downloaded it before the 422. GET /api/projects/{id}
and GET /api/customers/orders/{id} now put the stored size on each item.
No DB: mocked.
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from main import app  # noqa: E402
from app.services.file_sizes import add_file_sizes, stored_file_sizes  # noqa: E402

BIG_URL = "http://testserver/api/files/quote/" + "ab" * 32 + ".stl"
SMALL_URL = "http://testserver/api/files/quote/" + "cd" * 32 + ".stl"


def _db(rows):
    db = MagicMock()
    db.uploadedfile.find_many = AsyncMock(return_value=rows)
    return db


class TestStoredFileSizes(unittest.IsolatedAsyncioTestCase):

    async def test_sizes_by_plain_link_even_when_the_item_link_is_signed(self):
        db = _db([SimpleNamespace(fileUrl=BIG_URL, fileSizeBytes=250_000_000)])
        items = [{"fileUrl": BIG_URL + "?exp=1&sig=abc"}, {"fileUrl": SMALL_URL}, {"fileUrl": None}]
        await add_file_sizes(db, items, "fileUrl")
        self.assertEqual(items[0]["fileSizeBytes"], 250_000_000)
        self.assertNotIn("fileSizeBytes", items[1])  # no row: left out (unknown)
        where = db.uploadedfile.find_many.call_args.kwargs["where"]
        self.assertEqual(where, {"fileUrl": {"in": sorted([BIG_URL, SMALL_URL])}})

    async def test_lookup_failure_leaves_sizes_out(self):
        db = MagicMock()
        db.uploadedfile.find_many = AsyncMock(side_effect=RuntimeError("db down"))
        self.assertEqual(await stored_file_sizes(db, [BIG_URL]), {})

    async def test_no_links_no_query(self):
        db = _db([])
        await add_file_sizes(db, [{"fileUrl": None}], "fileUrl")
        db.uploadedfile.find_many.assert_not_called()


class TestProjectAndOrderRoutes(unittest.IsolatedAsyncioTestCase):

    async def test_get_project_items_carry_the_stored_size(self):
        project = MagicMock()
        project.model_dump.return_value = {
            "id": "p1", "name": "Project", "items": [{"id": "i1", "fileName": "big", "fileUrl": BIG_URL}],
        }
        db = MagicMock()
        db.project.find_unique = AsyncMock(return_value=project)
        db.uploadedfile.find_many = AsyncMock(return_value=[SimpleNamespace(fileUrl=BIG_URL, fileSizeBytes=250_000_000)])
        with patch("app.api.routes.projects.db", db), \
             patch("app.api.routes.projects._assert_project_access", lambda *a, **k: None), \
             patch("app.api.routes.projects.display_name_of", lambda p: "Project", create=True), \
             patch("app.services.project_names.display_name_of", lambda p: "Project"):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.get("/api/projects/p1")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["project"]["items"][0]["fileSizeBytes"], 250_000_000)

    async def test_get_order_items_carry_the_stored_size(self):
        order = MagicMock()
        order.userId = "user-1"
        order.model_dump.return_value = {
            "id": "o1", "userId": "user-1", "status": "pending", "items": [
                {"id": "it1", "fileName": "big.stl", "folderPath": BIG_URL, "quoteLine": None},
            ],
            "quoteLineItems": [], "adjustments": [],
        }
        order.items = []
        order.quoteLineItems = []
        order.adjustments = []
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        db.uploadedfile.find_many = AsyncMock(return_value=[SimpleNamespace(fileUrl=BIG_URL, fileSizeBytes=250_000_000)])
        identity = {k: None for k in ("name", "company", "email", "phone", "line1", "line2", "city", "state", "pincode", "country")}
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.resolve_order_customer_identity", return_value=identity), \
             patch("app.api.routes.customer.order_display_name", return_value="Order"):
            from app.api.routes.auth import get_current_user_optional
            app.dependency_overrides[get_current_user_optional] = lambda: {"id": "user-1", "role": "customer"}
            try:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                    res = await client.get("/api/customers/orders/o1")
            finally:
                app.dependency_overrides.pop(get_current_user_optional, None)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["items"][0]["fileSizeBytes"], 250_000_000)


if __name__ == "__main__":
    unittest.main()
