"""#481: quote recall vs. checkout, abandoned checkouts, and money that arrives
when the order can't take it. Mocked DB, no network."""

from datetime import datetime, timedelta, timezone
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException
from starlette.datastructures import Headers

from app.api.routes.customer import get_order, recall_order_quote
from app.services.payments.base import PaymentIntent, WebhookOutcome
from app.services.payments.service import create_payment_intent, handle_webhook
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

    async def test_an_abandoned_checkout_is_never_reused_because_reusable_lookups_filter_by_ttl(self):
        """Item 1: neither reusable-intent lookup may hand back a checkout older
        than the TTL, and stale rows must not be marked failed before gateway checks."""
        db, calls = _db_for_checkout(self._order())
        with patch("app.services.payments.service.db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.service.get_provider", return_value=_FakeProvider()):
            await create_payment_intent("o1")
        reuse_queries = [c[1] for c in calls if c[0] == "find_first" and c[1].get("status") == "pending"]
        self.assertEqual(len(reuse_queries), 2)
        for q in reuse_queries:
            self.assertIn("createdAt", q)
            self.assertIn("gte", q["createdAt"])
        pre_expiry = [c for c in calls if c[0] == "update_many" and "createdAt" in c[1]]
        self.assertEqual(pre_expiry, [])

    async def test_stale_captured_checkout_blocks_new_intent_with_409(self):
        """Item 1: if an old (> TTL) checkout was captured on the gateway,
        creating a new checkout must probe it, mark the order paid, and raise 409."""
        stale_row = SimpleNamespace(
            id="pay-stale",
            orderId="o1",
            gateway="razorpay",
            intentId="order_rzp_old",
            status="pending",
            amount=150000,
            createdAt=NOW - timedelta(minutes=PENDING_PAYMENT_TTL_MINUTES + 10),
        )
        order = self._order(status="pending_payment")
        order.paidAt = None
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        db.order.update_many = AsyncMock(return_value=1)
        db.payment.find_first = AsyncMock(return_value=None)
        db.payment.find_many = AsyncMock(return_value=[stale_row])
        db.payment.update = AsyncMock()
        db.payment.update_many = AsyncMock(return_value=1)
        db.payment.create = AsyncMock()
        db.activitylog.find_many = AsyncMock(return_value=[])
        db.activitylog.create = AsyncMock()

        provider = _FakeProvider()
        provider.is_intent_captured = AsyncMock(return_value=(True, 150000))

        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider):
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("o1")

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("already been captured", str(ctx.exception.detail))
        self.assertEqual(provider.create_calls, 0)
        db.payment.create.assert_not_awaited()
        db.payment.update.assert_awaited_once_with(
            where={"id": "pay-stale"},
            data={"status": "succeeded"},
        )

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
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status=status, paidAt=None, totalAmountPaise=150000, quoteLineItems=[])
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        db.payment.find_many = AsyncMock(return_value=[])
        tx = MagicMock()
        tx.query_raw = AsyncMock(return_value=[])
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

    async def test_stale_captured_checkout_blocks_recall_with_409_and_preserves_order(self):
        """Item 2: if a stale pending checkout was captured on the gateway,
        recall probes via verify_no_captured_payment (close_for_decline=False),
        marks the order paid, and returns 409 without cancelling lines or setting placed."""
        stale_row = SimpleNamespace(
            id="pay-stale",
            orderId="o1",
            gateway="razorpay",
            intentId="order_rzp_stale",
            status="pending",
            amount=150000,
            createdAt=NOW - timedelta(minutes=PENDING_PAYMENT_TTL_MINUTES + 5),
        )
        db, tx = self._dbs("pending_payment")
        db.order.update_many = AsyncMock(return_value=1)
        db.payment.find_many = AsyncMock(return_value=[stale_row])
        db.payment.update = AsyncMock()
        db.payment.update_many = AsyncMock(return_value=1)
        provider = _FakeProvider()
        provider.is_intent_captured = AsyncMock(return_value=(True, 150000))

        with patch("app.api.routes.customer.db", db), \
             patch("app.services.payments.service.db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider):
            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="o1", current_user=STAFF)

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(db.order.update_many.await_args_list[0].kwargs["data"], {"status": "paid"})
        tx.quotelineitem.update_many.assert_not_awaited()
        tx.order.update_many.assert_not_awaited()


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
        db.notificationevent.find_unique = AsyncMock(return_value=None)
        db.notificationevent.create = AsyncMock(return_value=SimpleNamespace(id="evt-1"))
        return db

    async def _webhook(self, db):
        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=_FakeProvider()), \
             patch("app.services.payments.service._alert_staff_payment_issue", AsyncMock()), \
             patch("app.services.notifications.process_event", AsyncMock()):
            await handle_webhook("razorpay", b"{}", Headers({}))

    async def test_a_payment_after_recall_is_kept_and_flagged_for_staff(self):
        db = self._db(SimpleNamespace(id="o1", status="placed", orderNumber="FW-1", totalAmountPaise=150000))
        await self._webhook(db)
        db.payment.update.assert_awaited_once()  # still recorded as succeeded
        data = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(data["action"], "payment_reconciliation_required")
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
                                                         "reason": "late_capture_review_required"},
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
        self.assertEqual(res["paymentReconciliation"][0]["reason"], "late_capture_review_required")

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
        db.notificationevent.find_unique = AsyncMock(return_value=None)
        db.notificationevent.create = AsyncMock(return_value=SimpleNamespace(id="evt-1"))

        provider = MagicMock(name="razorpay")
        provider.name = "razorpay"
        provider.parse_webhook = AsyncMock(return_value=WebhookOutcome(result="captured", intent_id="order_1", event_id="evt_1", amount_paise=150000))

        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider), \
             patch("app.services.notifications.process_event", AsyncMock()):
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
        self.assertEqual(data["action"], "payment_reconciliation_required")
        self.assertEqual(data["details"].data["reason"], "late_capture_review_required")

    async def test_expired_pending_recalled_then_capture_webhook_stays_placed_and_flags_once(self):
        """Item 7: an expired pending row is recalled to placed, then its
        capture webhook arrives. Order must stay placed, no paid/paidAt update
        occurs, and exactly one late_capture_review_required flag is written."""
        stale_row = SimpleNamespace(
            id="pay-exp",
            orderId="o1",
            gateway="razorpay",
            intentId="order_rzp_exp",
            status="pending",
            amount=150000,
            eventId=None,
            createdAt=NOW - timedelta(minutes=PENDING_PAYMENT_TTL_MINUTES + 10),
        )
        pending_order = SimpleNamespace(
            id="o1", orderNumber="FW-1", status="pending_payment",
            paidAt=None, totalAmountPaise=150000, quoteLineItems=[],
        )
        recalled_order = SimpleNamespace(
            id="o1", orderNumber="FW-1", status="placed",
            paidAt=None, totalAmountPaise=150000,
        )

        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=pending_order)
        db.payment.find_many = AsyncMock(return_value=[stale_row])
        db.payment.find_first = AsyncMock(return_value=None)
        db.payment.update = AsyncMock()
        db.order.update_many = AsyncMock(return_value=0)
        db.activitylog.find_many = AsyncMock(return_value=[])
        db.activitylog.find_first = AsyncMock(return_value=None)
        db.activitylog.create = AsyncMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[])

        tx = MagicMock()
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(return_value=pending_order)
        tx.order.update_many = AsyncMock(return_value=1)
        tx.payment.update_many = AsyncMock(return_value=1)
        tx.quotelineitem.update_many = AsyncMock(return_value=1)
        tx.activitylog.create = AsyncMock()
        tx.payment.find_first = AsyncMock(return_value=None)
        db.tx = MagicMock(side_effect=[_TxCtx(tx), _TxCtx(db)])
        db.query_raw = AsyncMock(return_value=[])

        provider = _FakeProvider(
            outcome=WebhookOutcome(result="captured", intent_id="order_rzp_exp", event_id="evt_exp", amount_paise=150000)
        )
        provider.is_intent_captured = AsyncMock(return_value=False)

        with patch("app.api.routes.customer.db", db), \
             patch("app.services.payments.service.db", db), \
             patch("app.services.production_gate.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider), \
             patch("app.services.payments.service._alert_staff_payment_issue", AsyncMock()):
            recall_res = await recall_order_quote(order_id="o1", current_user=STAFF)
            self.assertEqual(recall_res["status"], "placed")

            db.order.find_unique = AsyncMock(return_value=recalled_order)
            db.payment.find_first = AsyncMock(side_effect=[stale_row, None])
            await handle_webhook("razorpay", b"{}", Headers({}))

        db.order.update_many.assert_not_awaited()
        db.activitylog.create.assert_awaited_once()
        flag_data = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(flag_data["action"], "payment_reconciliation_required")
        self.assertEqual(flag_data["details"].data["reason"], "late_capture_review_required")


class CaptureAfterRecallWithAnEarlierDecline(unittest.IsolatedAsyncioTestCase):
    """#509 re-review: an earlier round was declined (L1 rejected), the new
    quote was accepted, its checkout abandoned and recalled. A capture on that
    checkout used to act on the OLD decline: L1 restored, order marked paid,
    no flag. The recall is the latest event, so staff are flagged instead."""

    async def test_a_capture_after_recall_never_restores_an_older_decline(self):
        payment = SimpleNamespace(id="pay-2", orderId="o1", gateway="razorpay", intentId="order_rzp_2",
                                  status="failed", amount=150000, eventId=None)
        placed_order = SimpleNamespace(id="o1", orderNumber="FW-1", status="placed", paidAt=None,
                                       totalAmountPaise=150000, totalAmount=1500.0)
        decline = SimpleNamespace(action="quote_declined", details={"quoteLineIds": ["L1"]})
        recall = SimpleNamespace(action="quote_recalled", details={})
        l1 = SimpleNamespace(id="L1", status="rejected", sentAt=NOW, calculatedPrice=1500.0)

        async def latest_log(where, order=None):
            actions = (where.get("action") or {}).get("in", [])
            return recall if "quote_recalled" in actions else decline  # the recall is newer

        db = MagicMock()
        db.payment.find_first = AsyncMock(side_effect=[payment, None])
        db.payment.update = AsyncMock()
        db.payment.find_many = AsyncMock(return_value=[])
        db.order.find_unique = AsyncMock(return_value=placed_order)
        db.order.update_many = AsyncMock(return_value=1)
        db.activitylog.find_many = AsyncMock(return_value=[])
        db.activitylog.find_first = AsyncMock(side_effect=latest_log)
        db.activitylog.create = AsyncMock()
        # Only the decline lookup (by id) finds L1; no line is sent or viewed.
        db.quotelineitem.find_many = AsyncMock(
            side_effect=lambda where, **kw: [l1] if "id" in where else [])
        db.quotelineitem.update_many = AsyncMock(return_value=1)
        db.query_raw = AsyncMock(return_value=[])
        db.tx = MagicMock(side_effect=lambda *a, **k: _TxCtx(db))
        provider = _FakeProvider(
            outcome=WebhookOutcome(result="captured", intent_id="order_rzp_2", event_id="evt_2", amount_paise=150000)
        )
        alert = AsyncMock()
        with patch("app.services.payments.service.db", db), \
             patch("app.services.payments.service.get_provider", return_value=provider), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            await handle_webhook("razorpay", b"{}", Headers({}))

        for call in db.order.update_many.await_args_list:
            self.assertNotEqual(call.kwargs["data"].get("status"), "paid")
            self.assertNotIn("paidAt", call.kwargs["data"])
        db.quotelineitem.update_many.assert_not_awaited()  # L1 stays rejected
        db.activitylog.create.assert_awaited_once()
        flag_data = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(flag_data["action"], "payment_reconciliation_required")
        self.assertEqual(flag_data["details"].data["reason"], "late_capture_review_required")
        alert.assert_awaited_once()


class ConfigValidationTests(unittest.TestCase):
    def test_pending_ttl_must_exceed_decline_lock(self):
        import importlib
        import os
        import app.services.production_gate as pg

        with patch.dict(os.environ, {"PAYMENT_INTENT_DECLINE_LOCK_SECONDS": "900", "PENDING_PAYMENT_TTL_MINUTES": "15"}):
            with self.assertRaises(ValueError):
                importlib.reload(pg)

        # Restore valid module state
        importlib.reload(pg)


if __name__ == "__main__":
    unittest.main()
