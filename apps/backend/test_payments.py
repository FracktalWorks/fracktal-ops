"""
payments.py — unit tests
==========================
Mocks db and razorpay.Client — no real DB, no real Razorpay API calls
(this repo has no route-test infra beyond direct function calls yet, see
CLAUDE.md). Same mocking pattern as test_slicer_cache.py.
"""

import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

import app.services.payments as payments_module
from app.services.payments import create_payment_intent, handle_webhook, is_gateway_method


def make_mock_order(order_id="order-1", total_amount_paise=150000, order_number="FW-TEST1"):
    order = MagicMock()
    order.id = order_id
    order.totalAmountPaise = total_amount_paise
    order.totalAmount = 1500.0
    order.orderNumber = order_number
    return order


class TestIsGatewayMethod(unittest.TestCase):
    def test_card_and_upi_are_gateway_methods(self):
        self.assertTrue(is_gateway_method("card"))
        self.assertTrue(is_gateway_method("upi"))

    def test_bank_transfer_and_pay_later_are_not(self):
        self.assertFalse(is_gateway_method("bank_transfer"))
        self.assertFalse(is_gateway_method("pay_later"))


class TestCreatePaymentIntent(unittest.IsolatedAsyncioTestCase):
    async def test_creates_razorpay_order_and_persists_pending_payment_row(self):
        order = make_mock_order()

        mock_razorpay_client = MagicMock()
        mock_razorpay_client.order.create = MagicMock(return_value={"id": "order_RZP123"})

        with patch("app.services.payments.db") as mock_db, \
             patch.dict("os.environ", {"RAZORPAY_KEY_ID": "rzp_test_key", "RAZORPAY_KEY_SECRET": "secret"}), \
             patch("app.services.payments.razorpay.Client", return_value=mock_razorpay_client):
            mock_db.order.find_unique = AsyncMock(return_value=order)
            mock_db.payment.create = AsyncMock()

            result = await create_payment_intent("order-1")

            self.assertEqual(result["intentId"], "order_RZP123")
            self.assertEqual(result["amount"], 150000)
            self.assertEqual(result["currency"], "INR")
            self.assertEqual(result["keyId"], "rzp_test_key")

            mock_razorpay_client.order.create.assert_called_once()
            call_kwargs = mock_razorpay_client.order.create.call_args[0][0]
            self.assertEqual(call_kwargs["amount"], 150000)
            self.assertEqual(call_kwargs["currency"], "INR")

            mock_db.payment.create.assert_called_once()
            created_data = mock_db.payment.create.call_args.kwargs["data"]
            self.assertEqual(created_data["gateway"], "razorpay")
            self.assertEqual(created_data["intentId"], "order_RZP123")
            self.assertEqual(created_data["status"], "pending")
            self.assertEqual(created_data["amount"], 150000)

    async def test_missing_order_raises_404(self):
        with patch("app.services.payments.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=None)
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("does-not-exist")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_missing_gateway_config_raises_503(self):
        order = make_mock_order()
        with patch("app.services.payments.db") as mock_db, \
             patch.dict("os.environ", {}, clear=True):
            mock_db.order.find_unique = AsyncMock(return_value=order)
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("order-1")
            self.assertEqual(ctx.exception.status_code, 503)


class TestHandleWebhook(unittest.IsolatedAsyncioTestCase):
    def _captured_event(self, event_id="evt_1", order_id="order_RZP123"):
        return json.dumps({
            "id": event_id,
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"order_id": order_id}}},
        }).encode()

    def _failed_event(self, event_id="evt_1", order_id="order_RZP123"):
        return json.dumps({
            "id": event_id,
            "event": "payment.failed",
            "payload": {"payment": {"entity": {"order_id": order_id}}},
        }).encode()

    async def test_bad_signature_raises_400(self):
        mock_razorpay_client = MagicMock()
        mock_razorpay_client.utility.verify_webhook_signature = MagicMock(
            side_effect=payments_module.razorpay.errors.SignatureVerificationError("bad sig")
        )
        with patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}), \
             patch("app.services.payments.razorpay.Client", return_value=mock_razorpay_client):
            with self.assertRaises(HTTPException) as ctx:
                await handle_webhook(self._captured_event(), "bad-signature")
            self.assertEqual(ctx.exception.status_code, 400)

    async def test_valid_capture_transitions_order_to_paid_exactly_once(self):
        payment = MagicMock()
        payment.id = "payment-1"
        payment.orderId = "order-1"
        payment.eventId = None

        mock_razorpay_client = MagicMock()
        mock_razorpay_client.utility.verify_webhook_signature = MagicMock(return_value=None)

        with patch("app.services.payments.db") as mock_db, \
             patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}), \
             patch("app.services.payments.razorpay.Client", return_value=mock_razorpay_client):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook(self._captured_event(event_id="evt_1"), "good-signature")

            mock_db.payment.update.assert_called_once_with(
                where={"id": "payment-1"}, data={"status": "succeeded", "eventId": "evt_1"}
            )
            mock_db.order.update_many.assert_called_once_with(
                where={"id": "order-1", "status": "pending_payment"}, data={"status": "paid"}
            )

    async def test_replayed_event_is_a_no_op(self):
        """The exact same eventId already recorded on this Payment -- a
        webhook redelivery must not re-transition the order or re-write
        the payment row."""
        payment = MagicMock()
        payment.id = "payment-1"
        payment.orderId = "order-1"
        payment.eventId = "evt_1"  # already processed

        mock_razorpay_client = MagicMock()
        mock_razorpay_client.utility.verify_webhook_signature = MagicMock(return_value=None)

        with patch("app.services.payments.db") as mock_db, \
             patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}), \
             patch("app.services.payments.razorpay.Client", return_value=mock_razorpay_client):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook(self._captured_event(event_id="evt_1"), "good-signature")

            mock_db.payment.update.assert_not_called()
            mock_db.order.update_many.assert_not_called()

    async def test_event_with_no_order_id_in_payload_is_ignored(self):
        """A webhook body with no payment.entity.order_id at all (not just
        an unrecognized event type -- payment.captured/.failed are both
        handled now, see test_payment_failed_marks_payment_row_failed
        below) short-circuits before any DB lookup."""
        mock_razorpay_client = MagicMock()
        mock_razorpay_client.utility.verify_webhook_signature = MagicMock(return_value=None)
        body = json.dumps({"id": "evt_2", "event": "payment.failed", "payload": {}}).encode()

        with patch("app.services.payments.db") as mock_db, \
             patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}), \
             patch("app.services.payments.razorpay.Client", return_value=mock_razorpay_client):
            mock_db.payment.find_first = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook(body, "good-signature")

            mock_db.payment.find_first.assert_not_called()
            mock_db.order.update_many.assert_not_called()

    async def test_unrecognized_event_type_is_ignored(self):
        mock_razorpay_client = MagicMock()
        mock_razorpay_client.utility.verify_webhook_signature = MagicMock(return_value=None)
        body = json.dumps({
            "id": "evt_3", "event": "payment.authorized",
            "payload": {"payment": {"entity": {"order_id": "order_RZP123"}}},
        }).encode()

        with patch("app.services.payments.db") as mock_db, \
             patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}), \
             patch("app.services.payments.razorpay.Client", return_value=mock_razorpay_client):
            mock_db.payment.find_first = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook(body, "good-signature")

            mock_db.payment.find_first.assert_not_called()
            mock_db.order.update_many.assert_not_called()

    async def test_payment_failed_marks_payment_row_failed(self):
        """payment.failed previously fell through as a silent no-op --
        the Payment row stayed 'pending' forever with no record a failure
        happened. Now marks it 'failed' but deliberately leaves Order.status
        alone (a staff call, not this webhook's)."""
        payment = MagicMock()
        payment.id = "payment-1"
        payment.orderId = "order-1"
        payment.eventId = None

        mock_razorpay_client = MagicMock()
        mock_razorpay_client.utility.verify_webhook_signature = MagicMock(return_value=None)

        with patch("app.services.payments.db") as mock_db, \
             patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}), \
             patch("app.services.payments.razorpay.Client", return_value=mock_razorpay_client):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook(self._failed_event(event_id="evt_1"), "good-signature")

            mock_db.payment.update.assert_called_once_with(
                where={"id": "payment-1"}, data={"status": "failed", "eventId": "evt_1"}
            )
            # Order.status is never touched by a failed payment -- that's a
            # staff decision (retry vs. cancel), not automatic.
            mock_db.order.update_many.assert_not_called()


class TestValidStatusesUnlocked(unittest.TestCase):
    def test_payment_statuses_are_now_accepted(self):
        import inspect
        from app.api.routes import customer as customer_module

        source = inspect.getsource(customer_module.update_order_status)
        for s in ("pending_payment", "paid", "cancelled", "refunded"):
            self.assertIn(s, source)


if __name__ == "__main__":
    unittest.main()
