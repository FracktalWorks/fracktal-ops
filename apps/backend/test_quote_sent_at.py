"""#297: My Quotes shows only what staff built and SENT to the customer.

A customer's own placed order (self-checkout) consumes quote lines and marks
them "accepted", so status alone can't keep them out of My Quotes; `sentAt`,
written only by POST /quotes/{id}/send, is the discriminator. Mocked DB, no
network -- runs in CI (test_customer_quotes.py covers the same flow against
a live local DB but is excluded from CI).
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import get_current_user  # noqa: E402
from app.api.routes.quotes import QuoteLineItemCreate, QuoteLineItemUpdate  # noqa: E402
from main import app  # noqa: E402

CUSTOMER = {"id": "33333333-3333-3333-3333-333333333333", "email": "owner@example.com", "role": "customer"}
STAFF = {"id": "55555555-5555-5555-5555-555555555555", "email": "staff@example.com", "role": "internal"}


class MyQuotesFilterTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)

    async def test_my_quotes_lists_only_sent_lines_not_status_matches(self):
        app.dependency_overrides[get_current_user] = lambda: CUSTOMER
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        with patch("app.api.routes.customer.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/customers/quotes")
        self.assertEqual(r.status_code, 200, r.text)
        where = db.quotelineitem.find_many.await_args.kwargs["where"]
        self.assertEqual(where.get("sentAt"), {"not": None})
        self.assertNotIn("status", where, "status can't tell a self-checkout line from a staff quote")
        self.assertTrue(where.get("OR"), "ownership scoping must stay")


class SendRecordsSentAtTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)

    async def test_send_stamps_sent_at_and_sender(self):
        app.dependency_overrides[get_current_user] = lambda: STAFF
        draft = SimpleNamespace(id="11111111-1111-1111-1111-111111111111", status="draft", calculatedPrice=100.0)
        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=draft)
        db.quotelineitem.update = AsyncMock(side_effect=RuntimeError("stop after the write"))
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.auth.db") as auth_db:
            auth_db.user.find_unique = AsyncMock(return_value=SimpleNamespace(**STAFF, name="S", phone=None, company=None))
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                await c.post(f"/api/quotes/{draft.id}/send", headers={"Authorization": "Bearer x"})
        data = db.quotelineitem.update.await_args.kwargs["data"]
        self.assertIsNotNone(data["sentAt"])
        self.assertEqual(data["sentById"], STAFF["id"])
        self.assertIn("sent", str(data["status"]))

    async def test_resend_of_a_sent_line_does_not_move_sent_at(self):
        app.dependency_overrides[get_current_user] = lambda: STAFF
        sent = SimpleNamespace(id="11111111-1111-1111-1111-111111111111", status="sent")
        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=sent)
        db.quotelineitem.update = AsyncMock()
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._serialize_line_item", return_value={"id": sent.id}), \
             patch("app.api.routes.auth.db") as auth_db:
            auth_db.user.find_unique = AsyncMock(return_value=SimpleNamespace(**STAFF, name="S", phone=None, company=None))
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post(f"/api/quotes/{sent.id}/send", headers={"Authorization": "Bearer x"})
        self.assertEqual(r.status_code, 200, r.text)
        db.quotelineitem.update.assert_not_awaited()


class SentAtIsServerOnlyTests(unittest.TestCase):
    def test_clients_cannot_mark_a_line_as_sent(self):
        for model in (QuoteLineItemCreate, QuoteLineItemUpdate):
            self.assertNotIn("sentAt", model.model_fields, model.__name__)
            self.assertNotIn("sentById", model.model_fields, model.__name__)

    def test_unknown_status_is_a_validation_error_not_a_500(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            QuoteLineItemCreate(status="shipped")


if __name__ == "__main__":
    unittest.main()
