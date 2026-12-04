"""
#449 M2: every price is stored as rupees and as paise, and the two must agree.

The card gateway charges the paise total while Record payment compared the
rupee one, and three writers (a staff price edit, the support-quote lines,
the price-check quote line's tax) set the rupees without the paise. These
tests pin the helper that keeps the pair in step and the writers and readers
that now use it. No database: the Prisma client is mocked.
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from fastapi import HTTPException

from app.services.money import paise_of, rupees_of, with_paise


class TestWithPaise(unittest.TestCase):
    def test_a_rupee_value_writes_its_paise(self):
        data = with_paise({"calculatedPrice": 490.63, "taxAmount": 88.31, "quantity": 2})
        self.assertEqual(data["calculatedPricePaise"], 49063)
        self.assertEqual(data["taxAmountPaise"], 8831)
        self.assertNotIn("quantityPaise", data)

    def test_a_stale_paise_in_the_payload_is_overwritten(self):
        data = with_paise({"totalAmount": 618.94, "totalAmountPaise": 1})
        self.assertEqual(data["totalAmountPaise"], 61894)

    def test_a_paise_value_alone_writes_its_rupees(self):
        data = with_paise({"unitPricePaise": 12345})
        self.assertEqual(data["unitPrice"], 123.45)

    def test_null_clears_both(self):
        data = with_paise({"materialCost": None})
        self.assertIsNone(data["materialCostPaise"])
        data = with_paise({"laborCostPaise": None})
        self.assertIsNone(data["laborCost"])

    def test_rounds_half_up(self):
        self.assertEqual(with_paise({"subtotal": 0.125})["subtotalPaise"], 13)
        self.assertEqual(with_paise({"subtotal": 1.005})["subtotalPaise"], 101)

    def test_an_atomic_increment_is_left_to_the_caller(self):
        data = with_paise({"subtotal": {"increment": 10.0}})
        self.assertNotIn("subtotalPaise", data)


class TestReadPaise(unittest.TestCase):
    def test_reads_the_paise_column(self):
        order = SimpleNamespace(totalAmount=600.0, totalAmountPaise=61894)
        self.assertEqual(paise_of(order, "totalAmount"), 61894)
        self.assertEqual(rupees_of(order, "totalAmount"), 618.94)

    def test_a_row_without_paise_falls_back_to_rupees(self):
        order = SimpleNamespace(totalAmount=618.94, totalAmountPaise=None)
        self.assertEqual(paise_of(order, "totalAmount"), 61894)

    def test_nothing_stored(self):
        item = SimpleNamespace(unitPrice=None, unitPricePaise=None)
        self.assertIsNone(paise_of(item, "unitPrice"))
        self.assertEqual(rupees_of(item, "unitPrice"), 0.0)


class TestStaffPriceEditWritesPaise(unittest.IsolatedAsyncioTestCase):
    async def test_patch_calculated_price_writes_its_paise(self):
        from app.api.routes import quotes

        mock_db = MagicMock()
        mock_db.quotelineitem.find_unique = AsyncMock(return_value=SimpleNamespace(id="q1", status="draft"))
        mock_db.quotelineitem.update = AsyncMock(return_value=SimpleNamespace(id="q1", orderId=None, status="draft"))
        with patch.object(quotes, "db", mock_db), patch.object(quotes, "_serialize_line_item", lambda x: x):
            await quotes.update_quote_line_item("q1", quotes.QuoteLineItemUpdate(calculatedPrice=200.0))

        data = mock_db.quotelineitem.update.await_args.kwargs["data"]
        self.assertEqual(data["calculatedPrice"], 200.0)
        self.assertEqual(data["calculatedPricePaise"], 20000)


class TestRecordPaymentReadsPaise(unittest.IsolatedAsyncioTestCase):
    async def test_the_amount_is_checked_against_the_paise_total(self):
        from app.api.routes import customer

        # The rupee column is out of step; the paise one is what the gateway charges.
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status="quote_approved",
                                totalAmount=600.0, totalAmountPaise=61894)
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order)
        body = customer.ManualPayment(method="bank_transfer", reference="UTR123456", amount=600.0)
        with patch.object(customer, "db", mock_db):
            with self.assertRaises(HTTPException) as ctx:
                await customer.record_manual_payment("o1", body, current_user={"id": "s1", "role": "internal"})
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("Rs 618.94", ctx.exception.detail)


class TestRecordPaymentAtConfirmed(unittest.IsolatedAsyncioTestCase):
    """#545: an unpaid card order that reached Confirmed records its payment
    and stays at Confirmed; it was refused (Confirmed -> Paid isn't a move)."""

    def _db(self, order):
        from unittest.mock import MagicMock
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.payment.find_first = AsyncMock(return_value=None)
        tx = MagicMock()
        tx.payment.create = AsyncMock(return_value=SimpleNamespace(id="pay-1"))
        tx.order.update = AsyncMock()
        tx.activitylog.create = AsyncMock()
        tx.notificationevent.find_unique = AsyncMock(return_value=None)
        tx.notificationevent.create = AsyncMock(return_value=SimpleNamespace(id="evt-1"))
        mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=tx)
        mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        return mock_db, tx

    async def test_confirmed_keeps_its_status_and_gets_paid_at(self):
        from app.api.routes import customer
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status="confirmed", paidAt=None,
                                paymentMethod="card", totalAmount=618.94, totalAmountPaise=61894)
        mock_db, tx = self._db(order)
        body = customer.ManualPayment(method="upi", reference="UTR123456", amount=618.94)
        with patch.object(customer, "db", mock_db), \
             patch.object(customer, "process_event", AsyncMock()):
            r = await customer.record_manual_payment("o1", body, current_user={"id": "s1", "role": "internal"})
        self.assertEqual(r["status"], "confirmed")
        data = tx.order.update.await_args.kwargs["data"]
        self.assertIn("paidAt", data)
        self.assertNotIn("status", data)
        tx.notificationevent.create.assert_awaited_once()
        self.assertEqual(tx.notificationevent.create.await_args.kwargs["data"]["eventType"], "payment.succeeded")

    async def test_quote_approved_still_moves_to_paid(self):
        from app.api.routes import customer
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status="quote_approved", paidAt=None,
                                paymentMethod="pay_later", totalAmount=618.94, totalAmountPaise=61894)
        mock_db, tx = self._db(order)
        body = customer.ManualPayment(method="bank_transfer", reference="UTR123456", amount=618.94)
        with patch.object(customer, "db", mock_db), \
             patch.object(customer, "process_event", AsyncMock()):
            r = await customer.record_manual_payment("o1", body, current_user={"id": "s1", "role": "internal"})
        self.assertEqual(r["status"], "paid")
        self.assertEqual(tx.order.update.await_args.kwargs["data"]["status"], "paid")
        tx.notificationevent.create.assert_awaited_once()
        self.assertEqual(tx.notificationevent.create.await_args.kwargs["data"]["eventType"], "payment.succeeded")

    async def test_an_unblocked_bank_transfer_order_at_confirmed_also_records_and_stays(self):
        """The server accepts any unpaid Confirmed order (the page offers the
        button only when it is blocked): the money is recorded, status unchanged."""
        from app.api.routes import customer
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status="confirmed", paidAt=None,
                                paymentMethod="bank_transfer", totalAmount=618.94, totalAmountPaise=61894)
        mock_db, tx = self._db(order)
        body = customer.ManualPayment(method="bank_transfer", reference="UTR123456", amount=618.94)
        with patch.object(customer, "db", mock_db), \
             patch.object(customer, "process_event", AsyncMock()):
            r = await customer.record_manual_payment("o1", body, current_user={"id": "s1", "role": "internal"})
        self.assertEqual(r["status"], "confirmed")
        self.assertEqual(list(tx.order.update.await_args.kwargs["data"]), ["paidAt"])
        tx.notificationevent.create.assert_awaited_once()
        self.assertEqual(tx.notificationevent.create.await_args.kwargs["data"]["eventType"], "payment.succeeded")

    async def test_a_paid_order_at_confirmed_is_refused(self):
        from datetime import datetime, timezone
        from app.api.routes import customer
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status="confirmed",
                                paidAt=datetime.now(timezone.utc), paymentMethod="card",
                                totalAmount=618.94, totalAmountPaise=61894)
        mock_db, tx = self._db(order)
        body = customer.ManualPayment(method="upi", reference="UTR123456", amount=618.94)
        with patch.object(customer, "db", mock_db):
            with self.assertRaises(HTTPException) as ctx:
                await customer.record_manual_payment("o1", body, current_user={"id": "s1", "role": "internal"})
        self.assertEqual(ctx.exception.status_code, 409)
        tx.payment.create.assert_not_awaited()

    async def test_in_production_is_still_refused(self):
        from app.api.routes import customer
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status="in_production", paidAt=None,
                                paymentMethod="card", totalAmount=618.94, totalAmountPaise=61894)
        mock_db, _ = self._db(order)
        body = customer.ManualPayment(method="upi", reference="UTR123456", amount=618.94)
        with patch.object(customer, "db", mock_db):
            with self.assertRaises(HTTPException) as ctx:
                await customer.record_manual_payment("o1", body, current_user={"id": "s1", "role": "internal"})
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
