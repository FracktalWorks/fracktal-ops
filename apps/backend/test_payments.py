"""
app.services.payments — unit tests
====================================
Three layers, tested in isolation, matching the PaymentProvider split:
  1. RazorpayProvider / PineLabsProvider — gateway-adapter logic only, no
     DB. Mocks the razorpay SDK / httpx respectively.
  2. service.py's orchestration (create_payment_intent/handle_webhook) —
     DB + dedupe/idempotency logic only, tested against a fake in-memory
     PaymentProvider, not a real gateway. This is the point of the split:
     the business logic (dedupe on eventId, where-guarded Order update)
     is now testable without ever touching Razorpay/Pine Labs mocking.
  3. get_provider's registry/selection behavior.

No real DB, no real gateway API calls anywhere in this file.
"""

import json
import unittest
from typing import Mapping, Optional
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers

from app.services.payments.base import PaymentIntent, PaymentProvider, WebhookOutcome
from app.services.payments.service import create_payment_intent, get_provider, handle_webhook, is_gateway_method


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


class TestGetProvider(unittest.TestCase):
    def test_defaults_to_razorpay(self):
        with patch.dict("os.environ", {"RAZORPAY_KEY_ID": "k", "RAZORPAY_KEY_SECRET": "s"}, clear=True):
            provider = get_provider()
            self.assertEqual(provider.name, "razorpay")

    def test_resolves_named_provider_explicitly(self):
        with patch.dict(
            "os.environ",
            {
                "PINELABS_CLIENT_ID": "c", "PINELABS_CLIENT_SECRET": "s",
                "PINELABS_MID": "m", "PINELABS_BASE_URL": "https://example.test",
            },
            clear=True,
        ):
            provider = get_provider("pinelabs")
            self.assertEqual(provider.name, "pinelabs")

    def test_unknown_provider_name_raises_404(self):
        with self.assertRaises(HTTPException) as ctx:
            get_provider("stripe")
        self.assertEqual(ctx.exception.status_code, 404)


# ─────────────────────────────────────────────────────────────────────────
# Layer 1a: RazorpayProvider — gateway-adapter logic, mocks the SDK only
# ─────────────────────────────────────────────────────────────────────────

class TestRazorpayProvider(unittest.IsolatedAsyncioTestCase):
    def _provider(self, mock_client):
        from app.services.payments.razorpay_provider import RazorpayProvider
        with patch.dict("os.environ", {"RAZORPAY_KEY_ID": "rzp_test_key", "RAZORPAY_KEY_SECRET": "secret"}), \
             patch("app.services.payments.razorpay_provider.razorpay.Client", return_value=mock_client):
            return RazorpayProvider()

    async def test_create_intent_returns_gateway_neutral_shape(self):
        mock_client = MagicMock()
        mock_client.order.create = MagicMock(return_value={"id": "order_RZP123"})
        provider = self._provider(mock_client)

        intent = await provider.create_intent(order_id="order-1", amount_paise=150000, receipt="FW-TEST1")

        self.assertEqual(intent.intent_id, "order_RZP123")
        self.assertEqual(intent.amount_paise, 150000)
        self.assertEqual(intent.currency, "INR")
        self.assertEqual(intent.client_config, {"keyId": "rzp_test_key"})
        mock_client.order.create.assert_called_once()
        call_kwargs = mock_client.order.create.call_args[0][0]
        self.assertEqual(call_kwargs["amount"], 150000)
        self.assertEqual(call_kwargs["receipt"], "FW-TEST1")

    async def test_missing_config_raises_503(self):
        from app.services.payments.razorpay_provider import RazorpayProvider
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(HTTPException) as ctx:
                RazorpayProvider()
            self.assertEqual(ctx.exception.status_code, 503)

    async def test_bad_signature_raises_400(self):
        import app.services.payments.razorpay_provider as rzp_module
        mock_client = MagicMock()
        mock_client.utility.verify_webhook_signature = MagicMock(
            side_effect=rzp_module.razorpay.errors.SignatureVerificationError("bad sig")
        )
        provider = self._provider(mock_client)
        with patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}):
            with self.assertRaises(HTTPException) as ctx:
                await provider.parse_webhook(b'{"id":"evt_1"}', Headers({"x-razorpay-signature": "bad"}))
            self.assertEqual(ctx.exception.status_code, 400)

    async def test_captured_event_parses_to_captured_outcome(self):
        mock_client = MagicMock()
        mock_client.utility.verify_webhook_signature = MagicMock(return_value=None)
        provider = self._provider(mock_client)
        body = json.dumps({
            "id": "evt_1", "event": "payment.captured",
            "payload": {"payment": {"entity": {"order_id": "order_RZP123"}}},
        }).encode()

        with patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}):
            outcome = await provider.parse_webhook(body, Headers({"x-razorpay-signature": "good"}))

        self.assertEqual(outcome, WebhookOutcome(intent_id="order_RZP123", event_id="evt_1", result="captured"))

    async def test_failed_event_parses_to_failed_outcome(self):
        mock_client = MagicMock()
        mock_client.utility.verify_webhook_signature = MagicMock(return_value=None)
        provider = self._provider(mock_client)
        body = json.dumps({
            "id": "evt_1", "event": "payment.failed",
            "payload": {"payment": {"entity": {"order_id": "order_RZP123"}}},
        }).encode()

        with patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}):
            outcome = await provider.parse_webhook(body, Headers({"x-razorpay-signature": "good"}))

        self.assertEqual(outcome.result, "failed")

    async def test_unrecognized_event_type_is_ignored(self):
        mock_client = MagicMock()
        mock_client.utility.verify_webhook_signature = MagicMock(return_value=None)
        provider = self._provider(mock_client)
        body = json.dumps({
            "id": "evt_3", "event": "payment.authorized",
            "payload": {"payment": {"entity": {"order_id": "order_RZP123"}}},
        }).encode()

        with patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}):
            outcome = await provider.parse_webhook(body, Headers({"x-razorpay-signature": "good"}))

        self.assertEqual(outcome.result, "ignored")

    async def test_event_with_no_order_id_is_ignored(self):
        mock_client = MagicMock()
        mock_client.utility.verify_webhook_signature = MagicMock(return_value=None)
        provider = self._provider(mock_client)
        body = json.dumps({"id": "evt_2", "event": "payment.failed", "payload": {}}).encode()

        with patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}):
            outcome = await provider.parse_webhook(body, Headers({"x-razorpay-signature": "good"}))

        self.assertEqual(outcome.result, "ignored")


# ─────────────────────────────────────────────────────────────────────────
# Layer 1b: PineLabsProvider — construction/config-gating + webhook
# signature verification only (create_intent's actual HTTP shape is
# explicitly unverified against real Pine Labs docs, see the module's own
# docstring -- not asserting on unconfirmed request/response field names).
# ─────────────────────────────────────────────────────────────────────────

class TestPineLabsProvider(unittest.IsolatedAsyncioTestCase):
    _ENV = {
        "PINELABS_CLIENT_ID": "test-client-id",
        "PINELABS_CLIENT_SECRET": "test-secret",
        "PINELABS_MID": "test-mid",
        "PINELABS_BASE_URL": "https://example.test",
    }

    async def test_missing_config_raises_503(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(HTTPException) as ctx:
                PineLabsProvider()
            self.assertEqual(ctx.exception.status_code, 503)

    async def test_constructs_with_full_config(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        with patch.dict("os.environ", self._ENV, clear=True):
            provider = PineLabsProvider()
            self.assertEqual(provider.name, "pinelabs")

    async def test_webhook_signature_must_match_hmac_of_raw_body(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        with patch.dict("os.environ", self._ENV, clear=True):
            provider = PineLabsProvider()
            with self.assertRaises(HTTPException) as ctx:
                await provider.parse_webhook(b'{"id":"evt_1","status":"SUCCESS"}', Headers({}))
            self.assertEqual(ctx.exception.status_code, 400)

    async def test_valid_signature_and_success_status_parses_to_captured(self):
        import hashlib
        import hmac as hmac_module
        from app.services.payments.pinelabs_provider import PineLabsProvider

        with patch.dict("os.environ", self._ENV, clear=True):
            provider = PineLabsProvider()
            body = json.dumps({"id": "evt_1", "orderId": "pl_order_1", "status": "SUCCESS"}).encode()
            sig = hmac_module.new(self._ENV["PINELABS_CLIENT_SECRET"].encode(), body, hashlib.sha256).hexdigest()

            outcome = await provider.parse_webhook(body, Headers({"x-pinelabs-signature": sig}))

        self.assertEqual(outcome, WebhookOutcome(intent_id="pl_order_1", event_id="evt_1", result="captured"))


# ─────────────────────────────────────────────────────────────────────────
# Layer 2: service.py's orchestration, against a fake in-memory provider.
# ─────────────────────────────────────────────────────────────────────────

class FakeProvider(PaymentProvider):
    """A minimal, real PaymentProvider implementation for exercising
    service.py's DB/dedupe logic without any gateway involved at all."""
    name = "fake"

    def __init__(self, intent: Optional[PaymentIntent] = None, outcome: Optional[WebhookOutcome] = None):
        self._intent = intent
        self._outcome = outcome

    async def create_intent(self, *, order_id: str, amount_paise: int, receipt: str) -> PaymentIntent:
        return self._intent or PaymentIntent(intent_id="fake_intent_1", amount_paise=amount_paise, currency="INR")

    async def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> WebhookOutcome:
        return self._outcome or WebhookOutcome(intent_id="fake_intent_1", event_id="evt_1", result="captured")


class TestCreatePaymentIntentOrchestration(unittest.IsolatedAsyncioTestCase):
    async def test_persists_pending_payment_row_under_the_providers_own_name(self):
        order = make_mock_order()
        fake = FakeProvider(intent=PaymentIntent(intent_id="fake_1", amount_paise=150000, currency="INR"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(return_value=order)
            mock_db.payment.create = AsyncMock()

            result = await create_payment_intent("order-1")

            self.assertEqual(result["intentId"], "fake_1")
            self.assertEqual(result["orderNumber"], "FW-TEST1")
            created_data = mock_db.payment.create.call_args.kwargs["data"]
            self.assertEqual(created_data["gateway"], "fake")
            self.assertEqual(created_data["status"], "pending")

    async def test_missing_order_raises_404(self):
        with patch("app.services.payments.service.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=None)
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("does-not-exist")
            self.assertEqual(ctx.exception.status_code, 404)


class TestHandleWebhookOrchestration(unittest.IsolatedAsyncioTestCase):
    async def test_captured_outcome_transitions_order_to_paid_exactly_once(self):
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_1", result="captured"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

            mock_db.payment.update.assert_called_once_with(
                where={"id": "payment-1"}, data={"status": "succeeded", "eventId": "evt_1"}
            )
            mock_db.order.update_many.assert_called_once_with(
                where={"id": "order-1", "status": "pending_payment"}, data={"status": "paid"}
            )

    async def test_replayed_event_is_a_no_op(self):
        payment = MagicMock(id="payment-1", orderId="order-1", eventId="evt_1")  # already processed
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_1", result="captured"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

            mock_db.payment.update.assert_not_called()
            mock_db.order.update_many.assert_not_called()

    async def test_ignored_outcome_never_touches_the_db(self):
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="", event_id="evt_9", result="ignored"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

            mock_db.payment.find_first.assert_not_called()

    async def test_failed_outcome_marks_payment_but_never_touches_order_status(self):
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_1", result="failed"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

            mock_db.payment.update.assert_called_once_with(
                where={"id": "payment-1"}, data={"status": "failed", "eventId": "evt_1"}
            )
            mock_db.order.update_many.assert_not_called()

    async def test_unmatched_intent_id_is_a_no_op(self):
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="no-such-intent", event_id="evt_1", result="captured"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=None)
            mock_db.payment.update = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

            mock_db.payment.update.assert_not_called()


class TestValidStatusesUnlocked(unittest.TestCase):
    def test_payment_statuses_are_now_accepted(self):
        import inspect
        from app.api.routes import customer as customer_module

        source = inspect.getsource(customer_module.update_order_status)
        for s in ("pending_payment", "paid", "cancelled", "refunded"):
            self.assertIn(s, source)


if __name__ == "__main__":
    unittest.main()
