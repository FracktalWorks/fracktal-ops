"""Regression tests for GET /api/quotes/ SQL filters (#646).

Runs in CI without a live Postgres connection by inspecting the generated
list and count SQL queries passed to db.query_raw.
"""

import os
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient

from main import app
from app.api.routes.auth import get_current_user


class TestQuotesListModelConfirmedExclusion(unittest.IsolatedAsyncioTestCase):
    async def test_list_and_count_queries_exclude_model_confirmed_orders(self):
        queries: list[str] = []

        async def fake_query_raw(sql: str, *args):
            queries.append(sql)
            if "count(*)" in sql.lower():
                return [{"c": 0}]
            return []

        app.dependency_overrides[get_current_user] = lambda: {"id": "staff-1", "role": "internal"}
        try:
            with patch("app.api.routes.quotes.db") as mock_db, \
                 patch("app.api.routes.quotes.resolve_file_names", AsyncMock(return_value={})):
                mock_db.query_raw = AsyncMock(side_effect=fake_query_raw)
                async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                    res_default = await ac.get("/api/quotes/")
                    res_with_drafts = await ac.get("/api/quotes/?includeSelfServeDrafts=true")
        finally:
            app.dependency_overrides.pop(get_current_user, None)

        self.assertEqual(res_default.status_code, 200, res_default.text)
        self.assertEqual(res_with_drafts.status_code, 200, res_with_drafts.text)
        # 2 requests x (list query + count query) = 4 queries; every one must
        # join orders and exclude model_confirmed while keeping NULL orders.
        self.assertEqual(len(queries), 4)
        for sql in queries:
            self.assertIn('LEFT JOIN "orders" o ON o.id = q."orderId"', sql)
            self.assertIn("(o.status IS NULL OR o.status != 'model_confirmed')", sql)


if __name__ == "__main__":
    unittest.main()
