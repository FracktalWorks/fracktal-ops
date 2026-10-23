"""Materials come back alphabetically for every caller (2026-10-23).

Newest-first put whatever was added last at the top of the customer's list:
ULTEM-1010 at Rs 220/g on production. A new part's default material is
chosen on the client (the cheapest), not by list position.
"""
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from main import app  # noqa: E402
from app.api.routes.auth import get_current_user  # noqa: E402


class MaterialOrder(unittest.IsolatedAsyncioTestCase):
    async def _get(self, path, staff=False):
        db = MagicMock()
        db.material.find_many = AsyncMock(return_value=[])
        if staff:
            app.dependency_overrides[get_current_user] = lambda: {"id": "s", "role": "internal"}
        try:
            with patch("app.api.routes.materials.db", db), patch("app.services.reference_cache.db", db):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                    r = await c.get(path)
        finally:
            app.dependency_overrides.pop(get_current_user, None)
        self.assertEqual(r.status_code, 200, r.text)
        return db.material.find_many.await_args.kwargs

    async def test_customer_list_is_alphabetical(self):
        self.assertEqual((await self._get("/api/materials/"))["order"], {"name": "asc"})

    async def test_staff_list_is_alphabetical(self):
        self.assertEqual((await self._get("/api/internal/materials/", staff=True))["order"], {"name": "asc"})


if __name__ == "__main__":
    unittest.main()
