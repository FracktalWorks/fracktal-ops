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


class TestFixtureHelper(unittest.TestCase):
    def test_fills_nested_order_items(self):
        from money_fixtures import paise_rows

        data = paise_rows({"totalAmount": 618.94,
                           "items": {"create": [{"unitPrice": 490.63, "totalPrice": 490.63}]}})
        self.assertEqual(data["totalAmountPaise"], 61894)
        self.assertEqual(data["items"]["create"][0]["totalPricePaise"], 49063)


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
        # The order lock and re-read inside the transaction (#549).
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(return_value=order)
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

    async def _record_after_a_change(self, before, now):
        """#549: the order read before the transaction is `before`; under the
        lock it has become `now`."""
        from app.api.routes import customer
        mock_db, tx = self._db(before)
        tx.order.find_unique = AsyncMock(return_value=now)
        body = customer.ManualPayment(method="upi", reference="UTR123456", amount=618.94)
        with patch.object(customer, "db", mock_db):
            with self.assertRaises(HTTPException) as ctx:
                await customer.record_manual_payment("o1", body, current_user={"id": "s1", "role": "internal"})
        # The lock comes before the re-read, and nothing is written.
        tx.query_raw.assert_awaited_once()
        self.assertIn("FOR UPDATE", tx.query_raw.await_args.args[0])
        tx.payment.create.assert_not_awaited()
        tx.order.update.assert_not_awaited()
        tx.activitylog.create.assert_not_awaited()
        return ctx.exception

    def _order(self, **kw):
        base = dict(id="o1", orderNumber="FW-1", status="pending_payment", paidAt=None,
                    paymentMethod="card", totalAmount=618.94, totalAmountPaise=61894)
        base.update(kw)
        return SimpleNamespace(**base)

    async def test_a_payment_recorded_or_captured_meanwhile_is_refused_549(self):
        from datetime import datetime, timezone
        e = await self._record_after_a_change(
            self._order(), self._order(status="paid", paidAt=datetime.now(timezone.utc)))
        self.assertEqual(e.status_code, 409)
        self.assertIn("already paid", e.detail)

    async def test_an_order_cancelled_meanwhile_is_refused_549(self):
        e = await self._record_after_a_change(self._order(), self._order(status="cancelled"))
        self.assertEqual(e.status_code, 409)

    async def test_an_order_repriced_meanwhile_is_refused_549(self):
        e = await self._record_after_a_change(
            self._order(), self._order(totalAmount=700.0, totalAmountPaise=70000))
        self.assertEqual(e.status_code, 400)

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


class TestRecordPaymentConcurrently(unittest.IsolatedAsyncioTestCase):
    """#549: two staff record a payment for one order at the same moment. A
    small stand-in for Postgres: the order row lock (SELECT ... FOR UPDATE)
    is held until the transaction ends, and writes apply only on commit."""

    def _store(self):
        import asyncio
        store = SimpleNamespace(
            order=dict(id="o1", orderNumber="FW-1", status="pending_payment", paidAt=None,
                       paymentMethod="card", totalAmount=618.94, totalAmountPaise=61894),
            payments=[], lock=asyncio.Lock(),
            events=SimpleNamespace(
                find_unique=AsyncMock(return_value=None),
                create=AsyncMock(return_value=SimpleNamespace(id="evt-1")),
            ),
        )

        async def read_order(**kwargs):
            await asyncio.sleep(0)
            return SimpleNamespace(**store.order)

        def tx():
            pending = {"order": {}, "payments": []}
            held = []

            async def query_raw(sql, *args):
                await store.lock.acquire()
                held.append(True)

            async def tx_read(**kwargs):
                await asyncio.sleep(0)
                return SimpleNamespace(**{**store.order, **pending["order"]})

            async def create(data):
                await asyncio.sleep(0)
                row = SimpleNamespace(id=f"p{len(store.payments) + len(pending['payments'])}",
                                      **{k: v for k, v in data.items() if k != "order"})
                pending["payments"].append(row)
                return row

            async def update(where, data):
                await asyncio.sleep(0)
                pending["order"].update(data)

            client = SimpleNamespace(
                query_raw=query_raw,
                order=SimpleNamespace(find_unique=tx_read, update=update),
                payment=SimpleNamespace(create=create),
                activitylog=SimpleNamespace(create=AsyncMock()),
                notificationevent=store.events,
            )

            class Transaction:
                async def __aenter__(self):
                    return client

                async def __aexit__(self, exc_type, exc, tb):
                    if exc_type is None:
                        store.order.update(pending["order"])
                        store.payments.extend(pending["payments"])
                    if held:
                        store.lock.release()
                    return False

            return Transaction()

        db = SimpleNamespace(
            order=SimpleNamespace(find_unique=read_order),
            payment=SimpleNamespace(find_first=AsyncMock(return_value=None)),
            tx=tx,
        )
        return store, db

    async def test_two_recordings_at_once_pay_the_order_once(self):
        import asyncio
        from app.api.routes import customer
        store, db = self._store()
        staff = {"id": "s1", "role": "internal"}
        with patch.object(customer, "db", db), \
             patch.object(customer, "process_event", AsyncMock()):
            results = await asyncio.gather(
                customer.record_manual_payment(
                    "o1", customer.ManualPayment(method="upi", reference="UTR111111", amount=618.94), staff),
                customer.record_manual_payment(
                    "o1", customer.ManualPayment(method="upi", reference="UTR222222", amount=618.94), staff),
                return_exceptions=True,
            )
        ok = [r for r in results if isinstance(r, dict)]
        refused = [r for r in results if isinstance(r, HTTPException)]
        self.assertEqual(len(ok), 1, results)
        self.assertEqual([r.status_code for r in refused], [409])
        self.assertEqual(len(store.payments), 1)
        self.assertEqual(store.order["status"], "paid")
        self.assertEqual(store.events.create.await_count, 1)


if __name__ == "__main__":
    unittest.main()
