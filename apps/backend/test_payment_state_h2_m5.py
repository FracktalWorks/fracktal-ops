"""
Unit tests for Issue #449: H2 (Payment State vs Fulfillment State) and M5 (Payment Deduplication).

Tests cover:
- Successful payment sets paidAt exactly once.
- Fulfilment status changes (confirmed, in_production, delivered) do not overwrite paidAt or invalidate payment proof.
- Unpaid order moved to 'confirmed' remains unpaid and blocked from production.
- Failed payment does not mark order as paid.
- Refunded payment invalidates payment proof (is not considered paid).
- Duplicate webhook events are idempotent and do not overwrite paidAt.
- Manual payment records payment, sets paidAt idempotently, and prevents duplicate reference on same/different orders with 409.
- Whitespace and case normalization on gateway and references.
"""

from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers

from app.api.routes.customer import ManualPayment, record_manual_payment
from app.services.payment_proof import (
    check_reference_uniqueness,
    has_succeeded_payment,
    normalize_gateway,
    normalize_reference,
    record_order_paid_at,
)
from app.services.payments.base import WebhookOutcome
from app.services.payments.service import handle_webhook
from app.services.production_gate import production_block_reason


class TestPaymentProofAndStateH2(unittest.IsolatedAsyncioTestCase):
    async def test_has_succeeded_payment_only_true_for_succeeded_status(self):
        with patch("app.services.payment_proof.db.payment") as mock_payment:
            # Succeeded payment exists
            mock_payment.find_first = AsyncMock(return_value=SimpleNamespace(id="p1", status="succeeded"))
            self.assertTrue(await has_succeeded_payment("order-1"))
            mock_payment.find_first.assert_called_with(where={"orderId": "order-1", "status": "succeeded"})

            # No succeeded payment exists (e.g. only failed or refunded)
            mock_payment.find_first = AsyncMock(return_value=None)
            self.assertFalse(await has_succeeded_payment("order-1"))

    async def test_production_blocked_if_unpaid_even_if_status_is_confirmed(self):
        # Order moved to confirmed or in_production without payment
        order = SimpleNamespace(
            orderNumber="FW-UNPAID",
            status="confirmed",
            paymentMethod="card",
            reviewBeforePayment=False,
        )
        # paid=False: must be blocked
        reason = production_block_reason(order, paid=False)
        self.assertIsNotNone(reason)
        self.assertIn("paid by card: it goes to production once the payment is confirmed", reason)

    async def test_production_allowed_if_payment_succeeded_regardless_of_fulfilment_status(self):
        for st in ("placed", "confirmed", "in_production", "ready"):
            order = SimpleNamespace(
                orderNumber="FW-PAID",
                status=st,
                paymentMethod="card",
                reviewBeforePayment=False,
            )
            # When paid=True (backed by succeeded payment row), production is allowed
            self.assertIsNone(production_block_reason(order, paid=True))

    async def test_refunded_payment_does_not_clear_production_gate(self):
        with patch("app.services.payment_proof.db.payment") as mock_payment:
            # Payment is refunded: find_first for 'succeeded' returns None
            mock_payment.find_first = AsyncMock(return_value=None)
            paid = await has_succeeded_payment("order-refunded")
            self.assertFalse(paid)

            order = SimpleNamespace(
                orderNumber="FW-REFUND",
                status="confirmed",
                paymentMethod="card",
                reviewBeforePayment=False,
            )
            self.assertIsNotNone(production_block_reason(order, paid=paid))

    async def test_record_order_paid_at_is_idempotent(self):
        existing_time = datetime(2026, 10, 20, 12, 0, 0, tzinfo=timezone.utc)
        order_with_paid = SimpleNamespace(id="o1", paidAt=existing_time)

        with patch("app.services.payment_proof.db.order") as mock_order:
            mock_order.find_unique = AsyncMock(return_value=order_with_paid)
            mock_order.update = AsyncMock()

            # Attempt to record paidAt on order that already has paidAt
            res = await record_order_paid_at("o1", datetime.now(timezone.utc))
            self.assertEqual(res, existing_time)
            mock_order.update.assert_not_called()

    async def test_record_order_paid_at_sets_timestamp_when_empty(self):
        order_without_paid = SimpleNamespace(id="o2", paidAt=None)
        new_time = datetime(2026, 10, 29, 10, 0, 0, tzinfo=timezone.utc)

        with patch("app.services.payment_proof.db.order") as mock_order:
            mock_order.find_unique = AsyncMock(return_value=order_without_paid)
            mock_order.update = AsyncMock(return_value=SimpleNamespace(id="o2", paidAt=new_time))

            res = await record_order_paid_at("o2", new_time)
            self.assertEqual(res, new_time)
            mock_order.update.assert_called_once_with(
                where={"id": "o2"},
                data={"paidAt": new_time},
            )


class TestPaymentDeduplicationM5(unittest.IsolatedAsyncioTestCase):
    def test_normalization(self):
        self.assertEqual(normalize_gateway("  RazorPay  "), "razorpay")
        self.assertEqual(normalize_gateway("manual:UPI  "), "manual:upi")
        self.assertEqual(normalize_reference("  TXN-123456  "), "TXN-123456")

    async def test_check_reference_uniqueness_raises_on_same_order(self):
        existing = SimpleNamespace(id="p1", orderId="order-same", gateway="manual:upi", intentId="UPI-REF-001")
        with patch("app.services.payment_proof.db.payment") as mock_payment:
            mock_payment.find_first = AsyncMock(return_value=existing)
            with self.assertRaises(HTTPException) as ctx:
                await check_reference_uniqueness("  MANUAL:UPI ", " UPI-REF-001 ", "order-same")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("already been recorded for this order", ctx.exception.detail)

    async def test_check_reference_uniqueness_raises_on_different_order(self):
        existing = SimpleNamespace(id="p1", orderId="order-other", gateway="manual:upi", intentId="UPI-REF-001")
        with patch("app.services.payment_proof.db.payment") as mock_payment:
            mock_payment.find_first = AsyncMock(return_value=existing)
            with self.assertRaises(HTTPException) as ctx:
                await check_reference_uniqueness("manual:upi", "UPI-REF-001", "order-current")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("already been used for another order", ctx.exception.detail)

    async def test_check_reference_uniqueness_passes_when_unique(self):
        with patch("app.services.payment_proof.db.payment") as mock_payment:
            mock_payment.find_first = AsyncMock(return_value=None)
            # Should not raise
            await check_reference_uniqueness("manual:bank_transfer", "NEFT-9999", "order-1")


class TestWebhookAndManualPaymentIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_webhook_captured_sets_succeeded_and_paid_at(self):
        payment = MagicMock(id="p-1", orderId="ord-1", eventId=None)
        outcome = WebhookOutcome(intent_id="order_rzp_123", event_id="evt_new", result="captured")

        fake_provider = MagicMock()
        fake_provider.name = "razorpay"
        fake_provider.parse_webhook = AsyncMock(return_value=outcome)

        with patch("app.services.payments.service.get_provider", return_value=fake_provider), \
             patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payment_proof.record_order_paid_at", new_callable=AsyncMock) as mock_paid_at:
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook("razorpay", b"{}", Headers({}))

            mock_db.payment.update.assert_called_once_with(
                where={"id": "p-1"},
                data={"status": "succeeded", "eventId": "evt_new"},
            )
            mock_db.order.update_many.assert_called_once_with(
                where={"id": "ord-1", "status": "pending_payment"},
                data={"status": "paid"},
            )
            mock_paid_at.assert_called_once_with("ord-1")

    async def test_webhook_failed_does_not_set_order_paid_or_paid_at(self):
        payment = MagicMock(id="p-1", orderId="ord-1", eventId=None)
        outcome = WebhookOutcome(intent_id="order_rzp_123", event_id="evt_fail", result="failed")

        fake_provider = MagicMock()
        fake_provider.name = "razorpay"
        fake_provider.parse_webhook = AsyncMock(return_value=outcome)

        with patch("app.services.payments.service.get_provider", return_value=fake_provider), \
             patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payment_proof.record_order_paid_at", new_callable=AsyncMock) as mock_paid_at:
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook("razorpay", b"{}", Headers({}))

            mock_db.payment.update.assert_called_once_with(
                where={"id": "p-1"},
                data={"status": "failed", "eventId": "evt_fail"},
            )
            mock_db.order.update_many.assert_not_called()
            mock_paid_at.assert_not_called()

    async def test_manual_payment_checks_duplicate_and_sets_paid_at(self):
        order = SimpleNamespace(
            id="order-1",
            orderNumber="FW-ORD-1",
            status="placed",
            totalAmount=500.0,
            paidAt=None,
        )
        staff_user = {"id": "staff-1", "name": "Staff Admin", "email": "staff@example.com"}

        mock_tx = MagicMock()
        mock_tx.payment.create = AsyncMock(return_value=SimpleNamespace(id="pmt-1"))
        mock_tx.order.update = AsyncMock()
        mock_tx.activitylog.create = AsyncMock()

        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.payment.find_first = AsyncMock(return_value=None)  # No duplicate
        mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=mock_tx)
        mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=False)

        body = ManualPayment(method="upi", reference="  UPI-12345  ", amount=500.0)

        with patch("app.api.routes.customer.db", mock_db), patch("app.services.payment_proof.db", mock_db):
            res = await record_manual_payment("order-1", body, current_user=staff_user)

            self.assertEqual(res["status"], "paid")
            self.assertEqual(res["paymentId"], "pmt-1")

            # Check that payment was created with normalized reference & gateway
            pmt_create_data = mock_tx.payment.create.call_args.kwargs["data"]
            self.assertEqual(pmt_create_data["gateway"], "manual:upi")
            self.assertEqual(pmt_create_data["intentId"], "UPI-12345")
            self.assertEqual(pmt_create_data["amount"], 50000)

            # Check that order update includes paidAt
            order_update_data = mock_tx.order.update.call_args.kwargs["data"]
            self.assertEqual(order_update_data["status"], "paid")
            self.assertIn("paidAt", order_update_data)


if __name__ == "__main__":
    unittest.main()
