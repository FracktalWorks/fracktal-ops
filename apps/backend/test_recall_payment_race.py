"""Regression tests for issue #481: concurrency race between quote recall and payment."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers

from app.api.routes.customer import get_order, recall_order_quote
from app.services.payments.base import PaymentIntent, WebhookOutcome
from app.services.payments.service import create_payment_intent, handle_webhook
from app.services.production_gate import (
    PENDING_PAYMENT_TTL_MINUTES,
    expire_stale_pending_payments,
    has_pending_payment,
    is_pending_payment_active,
)


class _TxCtx:
    def __init__(self, tx):
        self.tx = tx

    async def __aenter__(self):
        return self.tx

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeProvider:
    name = "razorpay"

    def __init__(self, *, intent=None, outcome=None):
        self._intent = intent or PaymentIntent(intent_id="order_rzp_1", amount_paise=150000, currency="INR")
        self._outcome = outcome or WebhookOutcome(intent_id="order_rzp_1", event_id="evt_1", result="captured")
        self.create_calls = 0

    async def create_intent(self, *, order_id: str, amount_paise: int, receipt: str) -> PaymentIntent:
        self.create_calls += 1
        return self._intent

    async def reuse_intent(self, intent_id: str, *, amount_paise: int):
        return None

    async def parse_webhook(self, raw_body: bytes, headers):
        return self._outcome


class TestPendingPaymentExpiry(unittest.IsolatedAsyncioTestCase):
    def test_active_vs_stale_pending_payment(self):
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
        fresh = SimpleNamespace(status="pending", createdAt=now - timedelta(minutes=5))
        stale = SimpleNamespace(
            status="pending",
            createdAt=now - timedelta(minutes=PENDING_PAYMENT_TTL_MINUTES + 5),
        )
        self.assertTrue(is_pending_payment_active(fresh, now=now))
        self.assertFalse(is_pending_payment_active(stale, now=now))

    async def test_has_pending_payment_ignores_stale_rows(self):
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
        stale = SimpleNamespace(
            id="pay-stale",
            status="pending",
            createdAt=now - timedelta(minutes=PENDING_PAYMENT_TTL_MINUTES + 10),
        )
        mock_db = MagicMock()
        mock_db.payment.find_many = AsyncMock(return_value=[stale])
        mock_db.payment.update_many = AsyncMock(return_value=1)

        self.assertFalse(await has_pending_payment("ord-1", client=mock_db, now=now))
        expired = await expire_stale_pending_payments("ord-1", client=mock_db, now=now)
        self.assertEqual(expired, 1)
        mock_db.payment.update_many.assert_awaited_once_with(
            where={"id": {"in": ["pay-stale"]}, "status": "pending"},
            data={"status": "failed"},
        )


class TestRecallPaymentSerialization(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.staff_user = {"id": "staff-1", "email": "staff@fracktal.in", "role": "internal"}

    async def test_recall_succeeds_when_only_stale_pending_payment_exists(self):
        now = datetime.now(timezone.utc)
        stale_payment = SimpleNamespace(
            id="pay-stale-1",
            status="pending",
            createdAt=now - timedelta(minutes=PENDING_PAYMENT_TTL_MINUTES + 15),
        )
        order = SimpleNamespace(
            id="ord-stale",
            orderNumber="FW-STALE-1",
            status="pending_payment",
            quoteLineItems=[],
        )

        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.payment.find_first = AsyncMock(return_value=None)
        mock_db.payment.find_many = AsyncMock(return_value=[stale_payment])

        tx = MagicMock()
        tx.order.find_unique = AsyncMock(return_value=order)
        tx.order.update_many = AsyncMock(return_value=1)
        tx.payment.find_first = AsyncMock(return_value=None)
        tx.payment.find_many = AsyncMock(return_value=[stale_payment])
        tx.payment.update_many = AsyncMock(return_value=1)
        tx.quotelineitem.update_many = AsyncMock(return_value=1)
        tx.activitylog.create = AsyncMock()
        mock_db.tx = MagicMock(return_value=_TxCtx(tx))

        with patch("app.api.routes.customer.db", mock_db), \
             patch("app.services.production_gate.db", mock_db):
            res = await recall_order_quote(order_id="ord-stale", current_user=self.staff_user)

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], "placed")
        tx.payment.update_many.assert_awaited_once_with(
            where={"id": {"in": ["pay-stale-1"]}, "status": "pending"},
            data={"status": "failed"},
        )
        tx.order.update_many.assert_awaited_once()

    async def test_recall_aborts_if_concurrent_payment_claims_order_before_tx_commit(self):
        """If create_payment_intent moves quote_approved -> pending_payment while recall
        is entering tx, recall's conditional update_many matches 0 rows and raises 409."""
        order_before = SimpleNamespace(
            id="ord-race",
            orderNumber="FW-RACE-1",
            status="quote_approved",
            quoteLineItems=[],
        )

        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order_before)
        mock_db.payment.find_first = AsyncMock(return_value=None)
        mock_db.payment.find_many = AsyncMock(return_value=[])

        tx = MagicMock()
        tx.order.find_unique = AsyncMock(return_value=order_before)
        tx.order.update_many = AsyncMock(return_value=0)
        tx.payment.find_first = AsyncMock(return_value=None)
        tx.payment.find_many = AsyncMock(return_value=[])
        tx.quotelineitem.update_many = AsyncMock(return_value=1)
        tx.activitylog.create = AsyncMock()
        mock_db.tx = MagicMock(return_value=_TxCtx(tx))

        with patch("app.api.routes.customer.db", mock_db), \
             patch("app.services.production_gate.db", mock_db):
            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="ord-race", current_user=self.staff_user)

        self.assertEqual(ctx.exception.status_code, 409)
        tx.activitylog.create.assert_not_awaited()

    async def test_create_payment_intent_rejects_409_when_recall_wins_race(self):
        """If recall moves quote_approved -> placed before create_payment_intent's
        conditional update_many executes, create_payment_intent aborts with 409
        and never calls the payment provider."""
        order = SimpleNamespace(
            id="ord-race-2",
            orderNumber="FW-RACE-2",
            status="quote_approved",
            totalAmountPaise=150000,
            totalAmount=1500.0,
        )
        provider = _FakeProvider()

        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.order.update_many = AsyncMock(return_value=0)
        mock_db.payment.find_first = AsyncMock(return_value=None)
        mock_db.payment.create = AsyncMock()

        with patch("app.services.payments.service.db", mock_db), \
             patch("app.services.payments.service.get_provider", return_value=provider):
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("ord-race-2")

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(provider.create_calls, 0)
        mock_db.payment.create.assert_not_awaited()


class TestLateCapturedWebhookReconciliation(unittest.IsolatedAsyncioTestCase):
    async def test_late_captured_webhook_after_recall_creates_durable_reconciliation_log(self):
        payment = SimpleNamespace(
            id="pay-late-1",
            orderId="ord-recalled",
            intentId="order_rzp_late",
            gateway="razorpay",
            amount=150000,
            eventId=None,
        )
        order = SimpleNamespace(
            id="ord-recalled",
            orderNumber="FW-REC-9",
            status="placed",
            quoteLineItems=[
                SimpleNamespace(id="ql-1", status="cancelled"),
                SimpleNamespace(id="ql-2", status="cancelled"),
            ],
        )
        provider = _FakeProvider(
            outcome=WebhookOutcome(intent_id="order_rzp_late", event_id="evt_late_1", result="captured")
        )

        mock_db = MagicMock()
        mock_db.payment.find_first = AsyncMock(return_value=payment)
        mock_db.payment.update = AsyncMock()
        mock_db.order.update_many = AsyncMock(return_value=0)
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.activitylog.find_many = AsyncMock(return_value=[])
        mock_db.activitylog.create = AsyncMock()

        with patch("app.services.payments.service.db", mock_db), \
             patch("app.services.payments.service.get_provider", return_value=provider):
            await handle_webhook("razorpay", b"{}", Headers({}))

        mock_db.payment.update.assert_awaited_once_with(
            where={"id": "pay-late-1"},
            data={"status": "succeeded", "eventId": "evt_late_1"},
        )
        mock_db.activitylog.create.assert_awaited_once()
        created_data = mock_db.activitylog.create.call_args.kwargs["data"]
        self.assertEqual(created_data["orderId"], "ord-recalled")
        self.assertEqual(created_data["action"], "payment_reconciliation_required")

    async def test_duplicate_late_webhook_is_idempotent(self):
        payment = SimpleNamespace(
            id="pay-late-2",
            orderId="ord-cancelled",
            intentId="order_rzp_cancel",
            gateway="razorpay",
            amount=220000,
            eventId=None,
        )
        order = SimpleNamespace(
            id="ord-cancelled",
            orderNumber="FW-CAN-1",
            status="cancelled",
            quoteLineItems=[SimpleNamespace(id="ql-9", status="cancelled")],
        )
        existing_log = SimpleNamespace(
            id="log-1",
            details={"paymentId": "pay-late-2", "eventId": "evt_cancel_1"},
        )
        provider = _FakeProvider(
            outcome=WebhookOutcome(intent_id="order_rzp_cancel", event_id="evt_cancel_2", result="captured")
        )

        mock_db = MagicMock()
        mock_db.payment.find_first = AsyncMock(return_value=payment)
        mock_db.payment.update = AsyncMock()
        mock_db.order.update_many = AsyncMock(return_value=0)
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.activitylog.find_many = AsyncMock(return_value=[existing_log])
        mock_db.activitylog.create = AsyncMock()

        with patch("app.services.payments.service.db", mock_db), \
             patch("app.services.payments.service.get_provider", return_value=provider):
            await handle_webhook("razorpay", b"{}", Headers({}))

        mock_db.activitylog.create.assert_not_awaited()

    async def test_get_order_exposes_payment_reconciliation_to_staff(self):
        order = MagicMock()
        order.id = "ord-recon"
        order.orderNumber = "FW-RECON-1"
        order.projectName = "Bracket"
        order.userId = "cust-1"
        order.status = "placed"
        order.reviewBeforePayment = True
        order.sentToProductionAt = None
        order.quoteLineItems = []
        order.items = []
        order.model_dump = MagicMock(return_value={
            "id": "ord-recon",
            "orderNumber": "FW-RECON-1",
            "status": "placed",
            "items": [],
            "quoteLineItems": [],
        })

        recon_log = SimpleNamespace(
            details={
                "paymentId": "pay-late-1",
                "intentId": "order_rzp_late",
                "amount": 150000,
                "orderStatus": "placed",
                "cancelledQuoteLineIds": ["ql-1"],
                "reason": "Captured payment received after quote recall/cancellation while order status was 'placed'.",
            },
            createdAt=datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc),
        )

        async def _find_log(where=None, order=None):
            if where and where.get("action") == "payment_reconciliation_required":
                return recon_log
            return None

        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.activitylog.find_first = AsyncMock(side_effect=_find_log)

        with patch("app.api.routes.customer.db", mock_db), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=True)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await get_order("ord-recon", current_user={"id": "staff-1", "role": "internal"})

        self.assertIsNotNone(res["paymentReconciliation"])
        self.assertEqual(res["paymentReconciliation"]["paymentId"], "pay-late-1")
        self.assertEqual(res["paymentReconciliation"]["cancelledQuoteLineIds"], ["ql-1"])
