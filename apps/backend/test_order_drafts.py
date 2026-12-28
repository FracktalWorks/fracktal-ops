"""#397: stale "Awaiting checkout" drafts -- empty ones are hidden, ones whose
quoted prices expired are labelled and refused at checkout (except review
submissions, where engineers set the price)."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.services.order_drafts import prices_expired_at  # noqa: E402

NOW = datetime(2026, 10, 15, tzinfo=timezone.utc)
PAST = NOW - timedelta(days=3)
FUTURE = NOW + timedelta(days=3)


class Expiry(unittest.TestCase):
    def test_earliest_past_expiry(self):
        lines = [SimpleNamespace(expiresAt=FUTURE), SimpleNamespace(expiresAt=PAST),
                 SimpleNamespace(expiresAt=PAST - timedelta(days=1))]
        self.assertEqual(prices_expired_at(lines, NOW), PAST - timedelta(days=1))

    def test_valid_missing_or_naive_dates(self):
        self.assertIsNone(prices_expired_at([SimpleNamespace(expiresAt=FUTURE), SimpleNamespace(expiresAt=None), None], NOW))
        naive_past = PAST.replace(tzinfo=None)
        self.assertEqual(prices_expired_at([SimpleNamespace(expiresAt=naive_past)], NOW), PAST)


def _checkout_body(order_id="o1"):
    return {"orderId": order_id, "cart": [],
            "customer": {"fullName": "Jane", "email": "jane@example.com", "phone": "9990001111"},
            "delivery": {"method": "pickup"}, "payment": {"method": "bank_transfer"}}


class Checkout(unittest.IsolatedAsyncioTestCase):
    async def _checkout(self, order, review):
        from main import app
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        db.customer.find_unique = AsyncMock(return_value=None)
        db.customer.create = AsyncMock(return_value=MagicMock(id="c1", name="Jane", email="jane@example.com"))
        db.order.update = AsyncMock(return_value=MagicMock(id="o1", orderNumber="FW-1", projectId=None))
        db.query_raw = AsyncMock()

        class _Tx:  # checkout updates the draft under its row lock (#574)
            async def __aenter__(self):
                return db

            async def __aexit__(self, *a):
                return False
        db.tx = MagicMock(return_value=_Tx())
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=review)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.post("/api/customers/checkout", json=_checkout_body()), db

    def _order(self, expires, review=False, items=True):
        line = SimpleNamespace(expiresAt=expires, filamentGrams=10.0)
        return SimpleNamespace(id="o1", userId=None, subtotal=100.0, projectId=None, reviewBeforePayment=review,
                               status="model_confirmed", orderNumber="FW-1",
                               items=[SimpleNamespace(quantity=1, quoteLine=line)] if items else [])

    async def test_expired_prices_are_refused(self):
        r, db = await self._checkout(self._order(PAST), review=False)
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("press Calculate", r.json()["detail"])
        db.order.update.assert_not_awaited()

    async def test_the_expiry_date_in_the_message_is_the_day_in_india(self):
        # Expired at 00:30 IST on 24 Dec (19:00 UTC on the 23rd).
        expired = datetime(2025, 12, 23, 19, 0, tzinfo=timezone.utc)
        r, _ = await self._checkout(self._order(expired), review=False)
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("The prices in this order expired on 24 Dec 2025.", r.json()["detail"])

    async def test_a_review_submission_with_expired_estimates_goes_through(self):
        r, _ = await self._checkout(self._order(PAST, review=True), review=True)
        self.assertEqual(r.status_code, 201, r.text)

    async def test_an_empty_draft_is_refused(self):
        r, _ = await self._checkout(self._order(FUTURE, items=False), review=False)
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("no parts left", r.json()["detail"])


class AwaitingList(unittest.IsolatedAsyncioTestCase):
    async def test_empty_drafts_hidden_and_expired_ones_labelled(self):
        from main import app
        from app.api.routes.auth import get_current_user_optional
        app.dependency_overrides[get_current_user_optional] = lambda: {"id": "u1", "role": "customer", "email": "a@b.c"}
        self.addCleanup(app.dependency_overrides.pop, get_current_user_optional, None)

        def order(oid, items):
            o = MagicMock(id=oid, items=items, projectName="Bracket")
            o.model_dump.return_value = {"id": oid, "createdAt": "2026-10-01", "items": []}
            return o
        stale, fresh, empty = order("o-stale", [1]), order("o-fresh", [1]), order("o-empty", [])
        db = MagicMock()
        db.order.find_many = AsyncMock(return_value=[stale, fresh, empty])
        db.order.count = AsyncMock(return_value=3)
        db.quotelineitem.find_many = AsyncMock(return_value=[
            SimpleNamespace(orderId="o-stale", expiresAt=datetime(2026, 9, 1, tzinfo=timezone.utc)),
            SimpleNamespace(orderId="o-fresh", expiresAt=datetime(2099, 1, 1, tzinfo=timezone.utc)),
        ])
        db.customer.find_first = AsyncMock(return_value=None)
        db.customer.find_many = AsyncMock(return_value=[])
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.order_display_name", return_value="Bracket"):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/customers/orders/all?status_filter=model_confirmed")
        self.assertEqual(r.status_code, 200, r.text)
        by_id = {o["id"]: o for o in r.json()["orders"]}
        self.assertEqual(set(by_id), {"o-stale", "o-fresh"})
        self.assertTrue(by_id["o-stale"]["pricesExpiredAt"].startswith("2026-09-01"))
        self.assertIsNone(by_id["o-fresh"]["pricesExpiredAt"])


if __name__ == "__main__":
    unittest.main()
