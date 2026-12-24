"""Loopholes found by the 2026-10-26 audit, each pinned.

- Parts could be removed from an order at any stage, including a paid one,
  lowering its total below what was paid.
- Registration had no rate limit.
- With email off, a logged email carried a resume link that reopened the
  customer's project for 7 days.
"""

import logging
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient

from main import app
from app.api.routes import auth
from app.services import email


def _order(status):
    return SimpleNamespace(
        id="o1", orderNumber="FW-AUD1", status=status, userId=None, deliveryCost=40.0,
        items=[SimpleNamespace(id="i1", totalPrice=100.0), SimpleNamespace(id="i2", totalPrice=50.0)],
    )


class PartRemoval(unittest.IsolatedAsyncioTestCase):
    async def _remove(self, status):
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=_order(status))
        db.orderitem.delete = AsyncMock()
        db.orderitem.find_many = AsyncMock(return_value=[SimpleNamespace(totalPrice=50.0, quantity=1)])
        db.order.update = AsyncMock()
        # The removal locks the order and works in a transaction (#402).
        db.tx.return_value.__aenter__ = AsyncMock(return_value=db)
        db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        db.query_raw = AsyncMock(return_value=[])
        db.orderitem.count = AsyncMock(return_value=2)
        with patch("app.api.routes.customer.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.delete("/api/customers/orders/o1/items/i1")
        return r, db

    async def test_not_once_the_order_is_placed(self):
        for status in ("placed", "paid", "in_production", "shipped"):
            r, db = await self._remove(status)
            self.assertEqual(r.status_code, 409, status)
            db.orderitem.delete.assert_not_called()

    async def test_at_checkout_the_total_is_recalculated_to_the_paisa(self):
        r, db = await self._remove("model_confirmed")
        self.assertEqual(r.status_code, 200, r.text)
        data = db.order.update.await_args.kwargs["data"]
        self.assertEqual((data["subtotal"], data["taxAmount"], data["totalAmount"]), (50.0, 9.0, 99.0))


class RegistrationLimit(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        auth._login_attempts.clear()
        self.addCleanup(auth._login_attempts.clear)

    async def test_the_sixth_registration_in_a_minute_is_refused(self):
        created = SimpleNamespace(id="u1", name="n", email="e@example.com", company=None)
        statuses = []
        with patch("app.api.routes.auth.db") as db, \
             patch("app.api.routes.auth.create_user_account", new=AsyncMock(return_value=(created, "tok"))):
            db.user.find_unique = AsyncMock(return_value=None)
            db.user.find_first = AsyncMock(return_value=None)
            db.user.find_many = AsyncMock(return_value=[])
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                for _ in range(6):
                    r = await c.post("/api/auth/register", json={
                        "name": "n", "email": f"r_{uuid.uuid4().hex[:8]}@example.com",
                        "password": "Str0ng-pass-123", "confirm_password": "Str0ng-pass-123",
                    })
                    statuses.append(r.status_code)
        self.assertEqual(statuses[:5], [201] * 5)
        self.assertEqual(statuses[5], 429)


class LoggedEmails(unittest.TestCase):
    def test_a_logged_link_does_not_work(self):
        with self.assertLogs(email.logger, level=logging.WARNING) as logs, patch.dict("os.environ", {"SMTP_HOST": ""}):
            email.send_email(to="a@example.com", subject="Resume",
                             body="Open:\nhttps://x/resume?token=eyJhbGciOi.payload.sig\nThanks")
        text = "\n".join(logs.output)
        self.assertNotIn("eyJhbGciOi", text)
        self.assertIn("token=<redacted>", text)


if __name__ == "__main__":
    unittest.main()
