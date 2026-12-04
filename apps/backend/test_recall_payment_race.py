"""#481: quote recall vs. checkout, abandoned checkouts, and money that arrives
when the order can't take it. Mocked DB, no network."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers

from app.api.routes.customer import get_order, recall_order_quote
from app.services.payments.base import PaymentIntent, WebhookOutcome
from app.services.payments.service import create_payment_intent, handle_webhook

RECONCILIATION_ACTION = "payment_reconciliation_required"
from app.services.production_gate import (
    PENDING_PAYMENT_TTL_MINUTES,
    expire_stale_pending_payments,
    has_pending_payment,
)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
CUTOFF = NOW - timedelta(minutes=PENDING_PAYMENT_TTL_MINUTES)
STAFF = {"id": "staff-1", "email": "staff@fracktal.in", "role": "internal"}


class _TxCtx:
    def __init__(self, tx):
        self.tx = tx

    async def __aenter__(self):
        return self.tx

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeProvider:
    name = "razorpay"

    def __init__(self, *, outcome=None):
        self._intent = PaymentIntent(intent_id="order_rzp_1", amount_paise=150000, currency="INR")
        self._outcome = outcome or WebhookOutcome(intent_id="order_rzp_1", event_id="evt_1", result="captured")
        self.create_calls = 0

    async def create_intent(self, *, order_id: str, amount_paise: int, receipt: str) -> PaymentIntent:
        self.create_calls += 1
        return self._intent

    async def reuse_intent(self, intent_id: str, *, amount_paise: int):
        return None

    async def parse_webhook(self, raw_body: bytes, headers):
        return self._outcome


class TTL(unittest.IsolatedAsyncioTestCase):
    async def test_only_a_young_pending_payment_counts_as_in_flight(self):
        client = MagicMock()
        client.payment.find_first = AsyncMock(return_value=None)
        self.assertFalse(await has_pending_payment("o1", client=client, now=NOW))
        where = client.payment.find_first.await_args.kwargs["where"]
        self.assertEqual(where, {"orderId": "o1", "status": "pending", "createdAt": {"gte": CUTOFF}})

    async def test_expiring_marks_only_old_pending_payments_failed(self):
        client = MagicMock()
        client.payment.update_many = AsyncMock(return_value=2)
        self.assertEqual(await expire_stale_pending_payments("o1", client=client, now=NOW), 2)
        client.payment.update_many.assert_awaited_once_with(
            where={"orderId": "o1", "status": "pending", "createdAt": {"lt": CUTOFF}},
            data={"status": "failed"},
        )


def _db_for_checkout(order, *, status_after_create="pending_payment", claimed=1):
    """A db where the first pending-payment lookup finds nothing and later
    ones find the row this checkout created. Records the order of calls."""
    db = MagicMock()
    calls = []
    created = SimpleNamespace(id="pay-new", intentId="order_rzp_1")
    after = SimpleNamespace(id=order.id, status=status_after_create)
    db.order.find_unique = AsyncMock(side_effect=[order, after])
    db.order.update_many = AsyncMock(return_value=claimed)
    db.payment.find_many = AsyncMock(return_value=[])

    async def update_many(where=None, data=None):
        calls.append(("update_many", where))
        return 0

    async def find_first(where=None, order=None):
        calls.append(("find_first", where))
        if where.get("status") == "succeeded":
            return None
        return created if db.payment.create.await_count else None

    db.payment.update_many = AsyncMock(side_effect=update_many)
    db.payment.find_first = AsyncMock(side_effect=find_first)
    db.payment.create = AsyncMock(return_value=created)
    return db, calls


class Checkout(unittest.IsolatedAsyncioTestCase):
    def _order(self, status="quote_approved"):
        return SimpleNamespace(id="o1", orderNumber="FW-1", status=status, totalAmountPaise=150000, totalAmount=1500.0)

    async def test_an_abandoned_checkout_is_closed_before_one_is_reused(self):
        """Review point 1: neither reuse lookup may hand back a checkout older
        than the TTL, so the expiry runs before them."""
        db, calls = _db_for_checkout(self._order())
        with patch("app.services.payments.service.db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.service.get_provider", return_value=_FakeProvider()):
            await create_payment_intent("o1")
        expiry = next(i for i, c in enumerate(calls) if c[0] == "update_many" and "createdAt" in c[1])
        reuse = [i for i, c in enumerate(calls) if c[0] == "find_first" and c[1].get("status") == "pending"]
        self.assertTrue(reuse)
        self.assertLess(expiry, reuse[0])

    async def test_recall_during_checkout_start_closes_the_new_payment(self):
        """Review point 4: if the order stopped awaiting payment while our row
        was being created, close the row and refuse."""
        db, calls = _db_for_checkout(self._order(status="pending_payment"), status_after_create="placed")
        with patch("app.services.payments.service.db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.service.get_provider", return_value=_FakeProvider()):
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("o1")
        self.assertEqual(ctx.exception.status_code, 409)
        closes = [c for c in db.payment.update_many.await_args_list if c.kwargs["where"].get("id") == "pay-new"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0].kwargs["data"], {"status": "failed"})

    async def test_a_recall_that_wins_the_claim_stops_checkout_before_the_gateway(self):
        provider = _FakeProvider()
        db, _ = _db_for_checkout(self._order(), claimed=0)
        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider):
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("o1")
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(provider.create_calls, 0)
        db.payment.create.assert_not_awaited()


class Recall(unittest.IsolatedAsyncioTestCase):
    def _dbs(self, status, *, live_pending=None, moved=1):
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status=status, quoteLineItems=[])
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        tx = MagicMock()
        tx.order.find_unique = AsyncMock(return_value=order)
        tx.order.update_many = AsyncMock(return_value=moved)
        tx.payment.update_many = AsyncMock(return_value=1)
        tx.quotelineitem.update_many = AsyncMock(return_value=1)
        tx.activitylog.create = AsyncMock()
        db.tx = MagicMock(return_value=_TxCtx(tx))

        async def find_first(where=None, **kw):
            if where.get("status") == "pending" and "createdAt" in where:
                return live_pending
            return None

        db.payment.find_first = AsyncMock(side_effect=find_first)
        tx.payment.find_first = AsyncMock(side_effect=find_first)
        return db, tx

    async def test_an_abandoned_checkout_no_longer_blocks_recall(self):
        db, tx = self._dbs("pending_payment")
        with patch("app.api.routes.customer.db", db), patch("app.services.production_gate.db", db):
            res = await recall_order_quote(order_id="o1", current_user=STAFF)
        self.assertEqual(res["status"], "placed")
        expiry = tx.payment.update_many.await_args.kwargs
        self.assertEqual(expiry["data"], {"status": "failed"})
        self.assertIn("lt", expiry["where"]["createdAt"])
        self.assertEqual(tx.order.update_many.await_args.kwargs["where"], {"id": "o1", "status": "pending_payment"})

    async def test_a_checkout_in_flight_still_blocks_recall(self):
        db, tx = self._dbs("pending_payment", live_pending=SimpleNamespace(id="pay-live"))
        with patch("app.api.routes.customer.db", db), patch("app.services.production_gate.db", db):
            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="o1", current_user=STAFF)
        self.assertEqual(ctx.exception.status_code, 409)
        tx.order.update_many.assert_not_awaited()

    async def test_a_checkout_that_claimed_the_order_first_wins(self):
        db, tx = self._dbs("quote_approved", moved=0)
        with patch("app.api.routes.customer.db", db), patch("app.services.production_gate.db", db):
            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="o1", current_user=STAFF)
        self.assertEqual(ctx.exception.status_code, 409)
        tx.activitylog.create.assert_not_awaited()


class LateMoney(unittest.IsolatedAsyncioTestCase):
    def _db(self, order, *, other_paid=None, existing_logs=()):
        payment = SimpleNamespace(id="pay-1", orderId=order.id, intentId="order_rzp_1", gateway="razorpay",
                                  amount=150000, eventId=None)
        db = MagicMock()

        async def find_first(where=None, **kw):
            if "intentId" in where:
                return payment
            return other_paid

        db.payment.find_first = AsyncMock(side_effect=find_first)
        db.payment.update = AsyncMock()
        db.query_raw = AsyncMock(return_value=[])
        db.tx.return_value.__aenter__ = AsyncMock(return_value=db)
        db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        db.order.update_many = AsyncMock(return_value=0)
        db.order.find_unique = AsyncMock(return_value=order)
        db.activitylog.find_many = AsyncMock(return_value=list(existing_logs))
        db.activitylog.find_first = AsyncMock(return_value=None)
        db.activitylog.create = AsyncMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        return db

    async def _webhook(self, db):
        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=_FakeProvider()), \
             patch("app.services.payments.service._alert_staff_payment_issue", AsyncMock()):
            await handle_webhook("razorpay", b"{}", Headers({}))

    async def test_a_payment_after_recall_is_kept_and_flagged_for_staff(self):
        db = self._db(SimpleNamespace(id="o1", status="placed", orderNumber="FW-1", totalAmountPaise=150000))
        await self._webhook(db)
        db.payment.update.assert_awaited_once()  # still recorded as succeeded
        data = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(data["action"], RECONCILIATION_ACTION)
        self.assertEqual(data["details"].data["reason"], "late_capture_review_required")
        self.assertEqual(data["details"].data["amountPaise"], 150000)

    async def test_a_second_payment_on_a_paid_order_is_flagged(self):
        """Review point 5."""
        db = self._db(SimpleNamespace(id="o1", status="paid", orderNumber="FW-1", totalAmountPaise=150000), other_paid=SimpleNamespace(id="pay-0"))
        await self._webhook(db)
        self.assertEqual(db.activitylog.create.await_args.kwargs["data"]["details"].data["reason"], "duplicate_capture_on_paid_order")

    async def test_the_orders_own_payment_is_not_flagged(self):
        db = self._db(SimpleNamespace(id="o1", status="paid", orderNumber="FW-1", totalAmountPaise=150000))
        await self._webhook(db)
        db.activitylog.create.assert_not_awaited()

    async def test_a_payment_is_flagged_once(self):
        db = self._db(SimpleNamespace(id="o1", status="cancelled", orderNumber="FW-1", totalAmountPaise=150000),
                      existing_logs=[SimpleNamespace(details={"paymentId": "pay-1"})])
        await self._webhook(db)
        db.activitylog.create.assert_not_awaited()


class Visibility(unittest.IsolatedAsyncioTestCase):
    """Review point 2: gateway ids reach staff, never customers."""

    def _order(self):
        order = MagicMock()
        order.id = "o1"
        order.orderNumber = "FW-1"
        order.projectName = "Bracket"
        order.project = None
        order.userId = "cust-1"
        order.status = "placed"
        order.reviewBeforePayment = True
        order.sentToProductionAt = None
        order.quoteLineItems = []
        order.items = []
        order.model_dump = MagicMock(return_value={"id": "o1", "orderNumber": "FW-1", "status": "placed",
                                                   "items": [], "quoteLineItems": []})
        return order

    async def _get(self, user, logs=None):
        if logs is None:
            logs = [SimpleNamespace(id="log-1", details={"paymentId": "pay-1", "gateway": "razorpay", "intentId": "order_rzp_1",
                                                         "amountPaise": 150000, "orderStatus": "placed",
                                                         "reason": "order_not_awaiting_payment"},
                                    createdAt=NOW)]
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=self._order())
        db.activitylog.find_many = AsyncMock(return_value=logs)
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            return await get_order("o1", current_user=user)

    async def test_staff_see_the_flag(self):
        res = await self._get(STAFF)
        self.assertIsInstance(res["paymentReconciliation"], list)
        self.assertEqual(len(res["paymentReconciliation"]), 1)
        self.assertEqual(res["paymentReconciliation"][0]["id"], "log-1")
        self.assertEqual(res["paymentReconciliation"][0]["intentId"], "order_rzp_1")
        self.assertEqual(res["paymentReconciliation"][0]["reason"], "order_not_awaiting_payment")

    async def test_staff_see_empty_list_when_no_reconciliation(self):
        res = await self._get(STAFF, logs=[])
        self.assertEqual(res["paymentReconciliation"], [])

    async def test_the_customer_never_does(self):
        res = await self._get({"id": "cust-1", "email": "c@example.com", "role": "customer"})
        self.assertNotIn("paymentReconciliation", res)


class WebhookPaidAtAndLateCaptureTests(unittest.IsolatedAsyncioTestCase):
    """#503 + #509: handle_webhook writes payment + status + paidAt in one tx,
    and a late capture after expiry/decline never sets paidAt or status='paid'."""

    async def test_pending_payment_capture_writes_status_and_paid_at_in_tx(self):
        payment = SimpleNamespace(id="pay-1", orderId="o1", gateway="razorpay", intentId="order_1", amount=150000, eventId=None)
        db = MagicMock()
        db.tx.return_value.__aenter__ = AsyncMock(return_value=db)
        db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        db.query_raw = AsyncMock(return_value=[])
        db.payment.find_first = AsyncMock(return_value=payment)
        db.payment.update = AsyncMock()
        db.order.find_unique = AsyncMock(return_value=SimpleNamespace(id="o1", status="pending_payment", orderNumber="FW-1", totalAmountPaise=150000))
        db.order.update_many = AsyncMock(side_effect=[1, 1])
        db.activitylog.find_many = AsyncMock(return_value=[])
        db.activitylog.create = AsyncMock()

        provider = MagicMock(name="razorpay")
        provider.name = "razorpay"
        provider.parse_webhook = AsyncMock(return_value=WebhookOutcome(result="captured", intent_id="order_1", event_id="evt_1", amount_paise=150000))

        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider):
            await handle_webhook("razorpay", b"{}", Headers({}))

        db.payment.update.assert_awaited_once_with(where={"id": "pay-1"}, data={"status": "succeeded", "eventId": "evt_1"})
        self.assertEqual(db.order.update_many.await_count, 2)
        self.assertEqual(db.order.update_many.await_args_list[0].kwargs["data"], {"status": "paid"})
        self.assertIn("paidAt", db.order.update_many.await_args_list[1].kwargs["data"])
        db.activitylog.create.assert_not_awaited()

    async def test_late_capture_after_decline_or_expiry_never_sets_paid_at(self):
        payment = SimpleNamespace(id="pay-2", orderId="o1", gateway="razorpay", intentId="order_2", amount=150000, eventId=None)
        db = MagicMock()
        db.tx.return_value.__aenter__ = AsyncMock(return_value=db)
        db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        db.query_raw = AsyncMock(return_value=[])
        db.payment.find_first = AsyncMock(side_effect=[payment, None])
        db.payment.update = AsyncMock()
        db.order.update_many = AsyncMock(return_value=0)
        db.order.find_unique = AsyncMock(return_value=SimpleNamespace(id="o1", status="placed", orderNumber="FW-1", paidAt=None, totalAmountPaise=150000))
        db.activitylog.find_many = AsyncMock(return_value=[])
        db.activitylog.find_first = AsyncMock(return_value=None)
        db.activitylog.create = AsyncMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[])

        provider = MagicMock()
        provider.name = "razorpay"
        provider.parse_webhook = AsyncMock(return_value=WebhookOutcome(result="captured", intent_id="order_2", event_id="evt_2", amount_paise=150000))

        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider), \
             patch("app.services.payments.service._alert_staff_payment_issue", AsyncMock()):
            await handle_webhook("razorpay", b"{}", Headers({}))

        db.order.update_many.assert_not_awaited()
        db.activitylog.create.assert_awaited_once()
        data = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(data["action"], RECONCILIATION_ACTION)
        self.assertEqual(data["details"].data["reason"], "late_capture_review_required")

    async def test_decline_between_15_and_30_minutes_capture_goes_to_reconciliation_not_paid(self):
        """#509 timer interaction: customer declines after 15-min lock lapses while intent
        is still within 30-min PENDING_PAYMENT_TTL_MINUTES -> capture must reconcile, not pay."""
        payment_created = NOW - timedelta(minutes=20)
        decline_created = NOW - timedelta(minutes=2)  # declined 18 min after intent started (between 15 and 30 min)
        payment = SimpleNamespace(
            id="pay-3", orderId="o1", gateway="razorpay", intentId="order_3",
            amount=150000, eventId=None, createdAt=payment_created,
        )
        decline_log = SimpleNamespace(details={"quoteLineIds": ["q-1"]}, createdAt=decline_created)
        declined_line = SimpleNamespace(id="q-1", status="rejected", sentAt=payment_created, calculatedPrice=1271.19)

        db = MagicMock()
        db.tx.return_value.__aenter__ = AsyncMock(return_value=db)
        db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        db.query_raw = AsyncMock(return_value=[])
        db.payment.find_first = AsyncMock(return_value=payment)
        db.payment.update = AsyncMock()
        db.order.find_unique = AsyncMock(return_value=SimpleNamespace(id="o1", status="placed", orderNumber="FW-1", paidAt=None, totalAmountPaise=150000))
        db.order.update_many = AsyncMock()
        db.quotelineitem.find_many = AsyncMock(side_effect=[[], [declined_line]])
        db.activitylog.find_many = AsyncMock(return_value=[])
        db.activitylog.find_first = AsyncMock(return_value=decline_log)
        db.activitylog.create = AsyncMock()

        provider = MagicMock()
        provider.name = "razorpay"
        provider.parse_webhook = AsyncMock(return_value=WebhookOutcome(result="captured", intent_id="order_3", event_id="evt_3", amount_paise=150000))

        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider), \
             patch("app.services.payments.service._alert_staff_payment_issue", AsyncMock()) as alert:
            await handle_webhook("razorpay", b"{}", Headers({}))

        db.order.update_many.assert_not_awaited()
        db.activitylog.create.assert_awaited_once()
        data = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(data["action"], RECONCILIATION_ACTION)
        self.assertEqual(data["details"].data["reason"], "late_capture_after_decline")
        alert.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
