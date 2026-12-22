"""Pre-checkout orders must not show up as placed orders.

A customer's Continue click creates an Order in 'model_confirmed' (#321)
before any checkout or payment. GET /api/customers/orders/all with no
status_filter feeds the internal Orders list, the dashboard counts and the
customer's My Orders, so it must exclude those rows from both the list and
`total`. status_filter=model_confirmed returns exactly those rows (the
"Awaiting checkout" view). Mocked DB, no network.
"""
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import get_current_user_optional  # noqa: E402
from main import app  # noqa: E402

CUSTOMER = {"id": "33333333-3333-3333-3333-333333333333", "email": "owner@example.com", "role": "customer"}
STAFF = {"id": "55555555-5555-5555-5555-555555555555", "email": "staff@example.com", "role": "internal"}
GUEST_ORDER_ID = "77777777-7777-7777-7777-777777777777"


class AwaitingCheckoutFilterTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)

    async def list_orders(self, user, query=""):
        app.dependency_overrides[get_current_user_optional] = lambda: user
        db = MagicMock()
        db.order.find_many = AsyncMock(return_value=[])
        db.order.count = AsyncMock(return_value=0)
        db.activitylog.find_many = AsyncMock(return_value=[])  # closed drafts (#574)
        with patch("app.api.routes.customer.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get(f"/api/customers/orders/all{query}")
        self.assertEqual(r.status_code, 200, r.text)
        return db

    def where_of(self, db):
        find_where = db.order.find_many.await_args.kwargs["where"]
        count_where = db.order.count.await_args.kwargs["where"]
        # list and total must be filtered identically, or counts drift.
        self.assertEqual(find_where, count_where)
        return find_where

    async def test_staff_default_list_excludes_model_confirmed(self):
        db = await self.list_orders(STAFF)
        self.assertEqual(self.where_of(db)["status"], {"not": "model_confirmed"})

    async def test_customer_default_list_excludes_model_confirmed(self):
        db = await self.list_orders(CUSTOMER)
        where = self.where_of(db)
        self.assertEqual(where["status"], {"not": "model_confirmed"})
        self.assertIn("OR", where)  # ownership scoping still applied

    async def test_guest_default_list_excludes_model_confirmed(self):
        db = await self.list_orders(None, f"?ids={GUEST_ORDER_ID}")
        where = self.where_of(db)
        self.assertEqual(where["status"], {"not": "model_confirmed"})
        self.assertEqual(where["id"], {"in": [GUEST_ORDER_ID]})

    async def test_awaiting_checkout_filter_returns_only_model_confirmed(self):
        for user in (STAFF, CUSTOMER):
            with self.subTest(role=user["role"]):
                db = await self.list_orders(user, "?status_filter=model_confirmed")
                self.assertEqual(self.where_of(db)["status"], "model_confirmed")

    async def test_explicit_status_filter_is_unchanged(self):
        db = await self.list_orders(STAFF, "?status_filter=in_production")
        self.assertEqual(self.where_of(db)["status"], "in_production")

    async def test_several_statuses_filter_list_and_total_alike(self):
        # The staff Today page asks for every open order at once, so delivered
        # and cancelled orders can't crowd it out of the row limit.
        db = await self.list_orders(STAFF, "?status_filter=placed,in_production,shipped")
        self.assertEqual(self.where_of(db)["status"], {"in": ["placed", "in_production", "shipped"]})

    async def test_an_unknown_status_in_the_list_is_a_400_not_a_500(self):
        for query in ("?status_filter=placed,bogus", "?status_filter=placed,model_confirmed", "?status_filter=,"):
            with self.subTest(query=query):
                app.dependency_overrides[get_current_user_optional] = lambda: STAFF
                db = MagicMock()
                db.order.find_many = AsyncMock(return_value=[])
                db.order.count = AsyncMock(return_value=0)
                with patch("app.api.routes.customer.db", db):
                    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                        r = await c.get(f"/api/customers/orders/all{query}")
                self.assertEqual(r.status_code, 400, r.text)
                db.order.find_many.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
