"""
Unpaid bank transfer / Pay Later orders wait for payment before production (#479).

Owner decision 2026-12-12: an unpaid bank_transfer or pay_later order that
skipped review is blocked like every other unpaid order. Staff can still send
it with a written reason (e.g. a trusted account on credit terms), which is
logged with who sent it. Card/UPI and review orders keep their hard gates
(no override). No database: the order and Prisma client are stand-ins.
"""

import datetime
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient

from main import app
from app.api.routes.auth import get_current_user
from app.api.routes.customer import _unpaid_production_override
from app.services.production_gate import can_override_unpaid, production_block_reason
from app.services.workflow_service import allowed_next_order_statuses


def order(method="bank_transfer", *, review=False, paid=False, status="placed"):
    return SimpleNamespace(
        id="o1", orderNumber="FW-1", status=status, paymentMethod=method, reviewBeforePayment=review,
        paidAt=datetime.datetime(2026, 12, 10) if paid else None, sentToProductionAt=None,
        items=[SimpleNamespace(quoteLineId=None)], customer=None, deliveryMethod="pickup", estimatedDays=3,
    )


class TheGate(unittest.TestCase):
    def test_unpaid_offline_orders_are_blocked_and_may_be_overridden(self):
        for method in ("bank_transfer", "pay_later"):
            o = order(method)
            self.assertIn("no payment is recorded", production_block_reason(o))
            self.assertIn(method.replace("_", " "), production_block_reason(o))
            self.assertTrue(can_override_unpaid(o))

    def test_enum_payment_methods_are_read_by_value(self):
        o = order(SimpleNamespace(value="pay_later"))
        self.assertIsNotNone(production_block_reason(o))
        self.assertTrue(can_override_unpaid(o))

    def test_paid_orders_are_never_blocked_and_need_no_override(self):
        for method in ("bank_transfer", "pay_later", "card", "upi"):
            o = order(method, paid=True)
            self.assertIsNone(production_block_reason(o))
            self.assertFalse(can_override_unpaid(o))

    def test_card_upi_and_review_orders_cannot_be_overridden(self):
        for o in (order("card"), order("upi"), order("pay_later", review=True), order("bank_transfer", review=True)):
            self.assertIsNotNone(production_block_reason(o))
            self.assertFalse(can_override_unpaid(o))

    def test_the_status_menu_no_longer_moves_an_unpaid_offline_order_toward_production(self):
        blocked = production_block_reason(order("bank_transfer")) is not None
        allowed = allowed_next_order_statuses("placed", production_blocked=blocked)
        self.assertNotIn("confirmed", allowed)
        self.assertNotIn("in_production", allowed)
        self.assertIn("cancelled", allowed)


class TheRoute(unittest.IsolatedAsyncioTestCase):
    """The optional JSON body reaches the route through FastAPI."""

    async def asyncSetUp(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "s1", "role": "internal", "name": "Ravi",
                                                              "email": "ravi@example.com"}
        self.addCleanup(app.dependency_overrides.pop, get_current_user, None)
        self.db = MagicMock()
        self.db.order.find_unique = AsyncMock(return_value=order("pay_later"))
        self.tx = MagicMock()
        self.tx.order.update_many = AsyncMock(return_value=1)
        self.tx.activitylog.create = AsyncMock()
        self.db.tx.return_value.__aenter__ = AsyncMock(return_value=self.tx)
        self.db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        for target, value in (("app.api.routes.customer.db", self.db),
                              ("app.api.routes.app_settings.get_app_setting", AsyncMock(return_value=""))):
            p = patch(target, value)
            p.start()
            self.addAsyncCleanup(p.stop)

    async def _post(self, **kwargs):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            return await c.post("/api/customers/orders/o1/send-to-production", **kwargs)

    async def test_no_body_is_refused_with_the_reason(self):
        r = await self._post()
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("record the payment, or send it to production with a reason", r.json()["detail"])
        self.tx.order.update_many.assert_not_called()

    async def test_a_reason_in_the_body_sends_it_and_is_logged(self):
        r = await self._post(json={"overrideReason": "Acme Ltd, net-30 terms agreed by Pavan"})
        self.assertEqual(r.status_code, 200, r.text)
        details = self.tx.activitylog.create.await_args.kwargs["data"]["details"].data
        self.assertEqual((details["unpaidOverrideReason"], details["by"]),
                         ("Acme Ltd, net-30 terms agreed by Pavan", "Ravi"))

    async def test_an_overlong_reason_is_rejected(self):
        r = await self._post(json={"overrideReason": "x" * 501})
        self.assertEqual(r.status_code, 422, r.text)
        self.tx.order.update_many.assert_not_called()

    async def test_customers_cannot_send(self):
        app.dependency_overrides[get_current_user] = lambda: {"id": "c1", "role": "customer"}
        r = await self._post(json={"overrideReason": "Acme Ltd, net-30 terms agreed"})
        self.assertEqual(r.status_code, 403, r.text)


class PaymentAfterAnUnpaidSend(unittest.IsolatedAsyncioTestCase):
    """Sent with a reason, the order moves on; its money arrives later and
    must still be recordable (review of #479: in_production -> paid is not a
    move, so record_manual_payment refused it and paidAt was never set)."""

    def _db(self, o):
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=o)
        db.payment.find_first = AsyncMock(return_value=None)
        tx = MagicMock()
        tx.payment.create = AsyncMock(return_value=SimpleNamespace(id="pay-1"))
        tx.order.update = AsyncMock()
        tx.activitylog.create = AsyncMock()
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(return_value=o)
        db.tx.return_value.__aenter__ = AsyncMock(return_value=tx)
        db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        return db, tx

    async def _record(self, o):
        from app.api.routes import customer
        db, tx = self._db(o)
        body = customer.ManualPayment(method="bank_transfer", reference="UTR998877", amount=1770.0)
        # Recording a payment also publishes a notification event (#307); that
        # has its own tests, here it only needs to succeed.
        with patch.object(customer, "db", db), \
             patch.object(customer, "publish_payment_event", AsyncMock(return_value=SimpleNamespace(id="evt-1"))), \
             patch.object(customer, "process_event", AsyncMock()):
            r = await customer.record_manual_payment("o1", body, current_user={"id": "s1", "role": "internal"})
        return r, tx

    def _sent(self, status):
        o = order("pay_later", status=status)
        o.sentToProductionAt = datetime.datetime(2026, 12, 12, 9, 0)
        o.totalAmount, o.totalAmountPaise = 1770.0, 177000
        return o

    async def test_a_sent_order_records_its_payment_and_keeps_its_status(self):
        for status in ("in_production", "quality_check", "ready", "shipped", "delivered"):
            r, tx = await self._record(self._sent(status))
            self.assertEqual(r["status"], status)
            self.assertEqual(list(tx.order.update.await_args.kwargs["data"]), ["paidAt"])

    async def test_an_old_send_left_at_pending_payment_moves_on_to_paid(self):
        # Sent before #479 from pending_payment (the send kept that status).
        r, tx = await self._record(self._sent("pending_payment"))
        self.assertEqual(r["status"], "paid")
        self.assertEqual(tx.order.update.await_args.kwargs["data"]["status"], "paid")

    async def test_a_cancelled_or_refunded_order_is_still_refused(self):
        from fastapi import HTTPException
        for status in ("cancelled", "refunded"):
            with self.assertRaises(HTTPException) as ctx:
                await self._record(self._sent(status))
            self.assertEqual(ctx.exception.status_code, 409)


class TheOrderPageRecord(unittest.IsolatedAsyncioTestCase):
    async def _read(self, log):
        db = MagicMock()
        db.activitylog.find_first = AsyncMock(return_value=log)
        with patch("app.api.routes.customer.db", db):
            return await _unpaid_production_override("o1")

    async def test_shows_who_sent_it_unpaid_and_why(self):
        log = SimpleNamespace(details={"by": "Ravi", "unpaidOverrideReason": "net-30 agreed"},
                              createdAt=datetime.datetime(2026, 12, 12, 9, 0))
        self.assertEqual(await self._read(log),
                         {"reason": "net-30 agreed", "by": "Ravi", "at": "2026-12-12T09:00:00"})

    async def test_a_normal_handoff_shows_nothing(self):
        self.assertIsNone(await self._read(SimpleNamespace(details={"by": "Ravi"}, createdAt=None)))
        self.assertIsNone(await self._read(None))


if __name__ == "__main__":
    unittest.main()
