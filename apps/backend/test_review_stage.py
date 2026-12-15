"""Submitted orders show where they are in the quote loop (no email yet):
needs a quote -> quote sent -> (rejected -> needs a revised quote)."""
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.services.review_stage import review_stage, NEEDS_QUOTE, QUOTE_SENT, QUOTE_REJECTED  # noqa: E402

SENT = datetime(2026, 10, 16, tzinfo=timezone.utc)


def order(review=True, status="placed"):
    return SimpleNamespace(reviewBeforePayment=review, status=status)


class Stage(unittest.TestCase):
    def test_the_customers_own_lines_dont_count_as_a_quote(self):
        own = SimpleNamespace(sentAt=None, status="accepted")
        self.assertEqual(review_stage(order(), [own]), NEEDS_QUOTE)

    def test_sent_viewed_and_rejected(self):
        self.assertEqual(review_stage(order(), [SimpleNamespace(sentAt=SENT, status="sent")]), QUOTE_SENT)
        self.assertEqual(review_stage(order(), [SimpleNamespace(sentAt=SENT, status="viewed")]), QUOTE_SENT)
        self.assertEqual(review_stage(order(), [SimpleNamespace(sentAt=SENT, status="rejected")]), QUOTE_REJECTED)
        # A revised quote sent after a rejection is what counts.
        self.assertEqual(review_stage(order(), [SimpleNamespace(sentAt=SENT, status="rejected"),
                                                SimpleNamespace(sentAt=SENT, status="sent")]), QUOTE_SENT)

    def test_only_unaccepted_review_orders(self):
        self.assertIsNone(review_stage(order(review=False), []))
        self.assertIsNone(review_stage(order(status="quote_approved"), []))
        self.assertIsNone(review_stage(order(status="paid"), []))


class OrdersList(unittest.IsolatedAsyncioTestCase):
    async def test_staff_list_carries_the_stage(self):
        from main import app
        from app.api.routes.auth import get_current_user_optional
        app.dependency_overrides[get_current_user_optional] = lambda: {"id": "s1", "role": "internal"}
        self.addCleanup(app.dependency_overrides.pop, get_current_user_optional, None)

        def o(oid, review, status):
            m = MagicMock(id=oid, reviewBeforePayment=review, status=status)
            m.model_dump.return_value = {"id": oid, "status": status, "createdAt": "2026-10-16"}
            return m
        db = MagicMock()
        db.order.find_many = AsyncMock(return_value=[o("a", True, "placed"), o("b", True, "placed"), o("c", False, "placed")])
        db.order.count = AsyncMock(return_value=3)
        db.activitylog.find_many = AsyncMock(return_value=[])  # closed drafts (#574)
        db.quotelineitem.find_many = AsyncMock(return_value=[SimpleNamespace(orderId="b", sentAt=SENT, status="sent")])
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.order_display_name", return_value="Bracket"):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/customers/orders/all")
        stages = {x["id"]: x["reviewStage"] for x in r.json()["orders"]}
        self.assertEqual(stages, {"a": NEEDS_QUOTE, "b": QUOTE_SENT, "c": None})
        # Only the review orders' quote lines are read.
        self.assertEqual(db.quotelineitem.find_many.await_args.kwargs["where"], {"orderId": {"in": ["a", "b"]}})


if __name__ == "__main__":
    unittest.main()
