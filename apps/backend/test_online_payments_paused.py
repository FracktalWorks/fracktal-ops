"""Online payment paused (2026-12-23): no Pay, staff collect and record it.

online_payments_enabled (app setting) is off by default. While off, the
customer pages hide every Pay button (they read it from /checkout-mode),
starting a payment is refused, and checkout always goes through review.
Also: an unconfigured gateway no longer leaves an accepted order stuck at
pending_payment (flow audit, 2026-12-23).
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from fastapi import HTTPException  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.services import checkout_mode  # noqa: E402


def _settings(values):
    async def get(key, default="", description=""):
        return values.get(key, default)
    return patch.object(checkout_mode, "get_app_setting", side_effect=get)


class Switch(unittest.IsolatedAsyncioTestCase):
    async def test_online_payment_is_off_by_default(self):
        with _settings({}):
            self.assertFalse(await checkout_mode.online_payments_enabled())

    async def test_instant_payment_needs_online_payment(self):
        with _settings({"instant_payment_enabled": "true"}):
            self.assertTrue(await checkout_mode.review_before_payment())
        with _settings({"instant_payment_enabled": "true", "online_payments_enabled": "true"}):
            self.assertFalse(await checkout_mode.review_before_payment())

    async def test_the_customer_pages_learn_it_from_checkout_mode(self):
        from main import app
        with _settings({}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/customers/checkout-mode")
        self.assertEqual(r.json(), {"reviewBeforePayment": True, "onlinePaymentsEnabled": False})


class StartingAPayment(unittest.IsolatedAsyncioTestCase):
    async def test_it_is_refused_while_paused_and_nothing_starts(self):
        from main import app
        order = SimpleNamespace(id="o1", userId=None, status="quote_approved")
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        create = AsyncMock()
        with patch("app.api.routes.payments.db", db), \
             patch("app.api.routes.payments.payments_service.create_payment_intent", create), \
             patch("app.services.checkout_mode.online_payments_enabled", AsyncMock(return_value=False)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/orders/o1/payment-intent")
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()["detail"]["code"], "online_payment_paused")
        create.assert_not_awaited()

    async def test_an_unconfigured_gateway_leaves_the_order_as_it_was(self):
        # It used to claim quote_approved -> pending_payment first, then fail
        # on the missing gateway keys with nothing to hand the order back.
        from app.services.payments import service
        order = SimpleNamespace(id="o1", status="quote_approved", totalAmount=1000.0, totalAmountPaise=100000,
                                paidAt=None)
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        db.order.update_many = AsyncMock(return_value=1)
        gateway_down = HTTPException(503, "Payment gateway is not configured")
        with patch.object(service, "db", db), \
             patch.object(service, "get_provider", side_effect=gateway_down), \
             patch("app.services.production_gate.is_paid", return_value=False):
            with self.assertRaises(HTTPException) as e:
                await service.create_payment_intent("o1")
        self.assertEqual(e.exception.status_code, 503)
        db.order.update_many.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
