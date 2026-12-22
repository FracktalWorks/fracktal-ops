import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient

from app.api.routes.auth import get_current_user
from main import app


class TestCustomerSearchRoute(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)

    async def test_requires_internal_or_admin_authorization(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            unauth = await client.get("/api/customers/search?q=asha")
        self.assertEqual(unauth.status_code, 401)

        app.dependency_overrides[get_current_user] = lambda: {"id": "cust-1", "role": "customer"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            forbidden = await client.get("/api/customers/search?q=asha")
        self.assertEqual(forbidden.status_code, 403)

    async def test_blank_or_single_char_query_returns_empty_without_db_call(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "staff-1", "role": "internal"}
        db_mock = MagicMock()
        db_mock.customer.find_many = AsyncMock()
        db_mock.customer.count = AsyncMock()

        with patch("app.api.routes.customer.db", db_mock):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                empty_res = await client.get("/api/customers/search")
                short_res = await client.get("/api/customers/search?q=%20a%20")

        self.assertEqual(empty_res.status_code, 200)
        self.assertEqual(empty_res.json(), {"customers": [], "total": 0})
        self.assertEqual(short_res.status_code, 200)
        self.assertEqual(short_res.json(), {"customers": [], "total": 0})
        db_mock.customer.find_many.assert_not_awaited()

    async def test_search_matches_case_insensitively_and_returns_supported_fields_only(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "staff-1", "role": "internal"}
        row = SimpleNamespace(
            id="cust-1",
            name="Asha Rao",
            email="asha@fracktal.in",
            company="Fracktal Works",
            phone="+91 9876543210",
            orders=[{"id": "ord-secret"}],
            address="Should not leak",
        )
        db_mock = MagicMock()
        db_mock.customer.find_many = AsyncMock(return_value=[row])
        db_mock.customer.count = AsyncMock(return_value=1)

        with patch("app.api.routes.customer.db", db_mock):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                res = await client.get("/api/customers/search?q=%20Fracktal%20&limit=10")

        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(
            data["customers"],
            [
                {
                    "id": "cust-1",
                    "name": "Asha Rao",
                    "email": "asha@fracktal.in",
                    "company": "Fracktal Works",
                    "phone": "+91 9876543210",
                }
            ],
        )
        find_kwargs = db_mock.customer.find_many.await_args.kwargs
        self.assertEqual(find_kwargs["take"], 10)
        self.assertEqual(
            find_kwargs["where"],
            {
                "OR": [
                    {"name": {"contains": "Fracktal", "mode": "insensitive"}},
                    {"company": {"contains": "Fracktal", "mode": "insensitive"}},
                    {"email": {"contains": "Fracktal", "mode": "insensitive"}},
                ]
            },
        )

    async def test_validates_limit_bounds_and_keeps_list_customers_email_filter(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "admin-1", "role": "admin"}
        db_mock = MagicMock()
        db_mock.customer.find_many = AsyncMock(return_value=[])
        db_mock.customer.count = AsyncMock(return_value=0)

        with patch("app.api.routes.customer.db", db_mock):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                bad_limit = await client.get("/api/customers/search?q=asha&limit=99")
                list_res = await client.get("/api/customers/?email=asha@")

        self.assertEqual(bad_limit.status_code, 422)
        self.assertEqual(list_res.status_code, 200)
        list_where = db_mock.customer.find_many.await_args.kwargs["where"]
        self.assertEqual(list_where, {"email": {"contains": "asha@", "mode": "insensitive"}})


if __name__ == "__main__":
    unittest.main()
