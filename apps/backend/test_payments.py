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

import hashlib
import hmac
import json
import unittest
from types import SimpleNamespace
from typing import Mapping, Optional
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers

from app.services.payments.base import PaymentIntent, PaymentProvider, WebhookOutcome
from app.services.payments.service import (
    create_payment_intent,
    get_provider,
    handle_webhook,
    is_gateway_method,
    verify_no_captured_payment,
)


def make_mock_order(order_id="order-1", total_amount_paise=150000, order_number="FW-TEST1", status="pending_payment"):
    order = MagicMock()
    order.id = order_id
    order.totalAmountPaise = total_amount_paise
    order.totalAmount = 1500.0
    order.orderNumber = order_number
    order.status = status
    order.paidAt = None  # paid means paidAt (#503)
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

    async def test_reuse_intent_reopens_the_same_order_without_a_gateway_call(self):
        # #208/#265: Razorpay is the one gateway whose open orders can be
        # re-checked-out, so it MUST override reuse_intent. The base class
        # default returns None, which silently makes every retry create a
        # new gateway order -- a regression #234 briefly reintroduced.
        mock_client = MagicMock()
        provider = self._provider(mock_client)

        intent = await provider.reuse_intent("order_RZP_OLD", amount_paise=150000)

        self.assertIsNotNone(intent)
        self.assertEqual(intent.intent_id, "order_RZP_OLD")
        self.assertEqual(intent.amount_paise, 150000)
        self.assertEqual(intent.client_config, {"keyId": "rzp_test_key"})
        mock_client.order.create.assert_not_called()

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

    async def test_is_intent_captured_checks_live_payments_and_order_status(self):
        mock_client = MagicMock()
        mock_client.order.payments = MagicMock(return_value={"items": [{"id": "pay_1", "status": "captured"}]})
        provider = self._provider(mock_client)
        self.assertTrue(await provider.is_intent_captured("order_RZP123"))

        mock_client.order.payments = MagicMock(return_value={"items": [{"id": "pay_2", "status": "failed"}]})
        mock_client.order.fetch = MagicMock(return_value={"id": "order_RZP123", "status": "attempted"})
        self.assertFalse(await provider.is_intent_captured("order_RZP123"))

    async def test_is_intent_captured_fails_closed_on_gateway_error(self):
        mock_client = MagicMock()
        mock_client.order.payments = MagicMock(side_effect=RuntimeError("network timeout"))
        provider = self._provider(mock_client)
        with self.assertRaises(HTTPException) as ctx:
            await provider.is_intent_captured("order_RZP123")
        self.assertEqual(ctx.exception.status_code, 502)

    async def test_event_with_no_order_id_is_ignored(self):
        mock_client = MagicMock()
        mock_client.utility.verify_webhook_signature = MagicMock(return_value=None)
        provider = self._provider(mock_client)
        body = json.dumps({"id": "evt_2", "event": "payment.failed", "payload": {}}).encode()

        with patch.dict("os.environ", {"RAZORPAY_WEBHOOK_SECRET": "whsec"}):
            outcome = await provider.parse_webhook(body, Headers({"x-razorpay-signature": "good"}))

        self.assertEqual(outcome.result, "ignored")

    async def test_close_intent_reports_unsupported_and_refund_calls_razorpay_sdk(self):
        mock_client = MagicMock()
        mock_client.payment.refund = MagicMock(return_value={"id": "rfnd_123"})
        provider = self._provider(mock_client)

        self.assertFalse(await provider.close_intent("order_RZP123"))
        refund_id = await provider.refund_payment(
            intent_id="order_RZP123",
            amount_paise=150000,
            gateway_payment_id="pay_abc",
            reason="Order cancelled before capture",
        )
        self.assertEqual(refund_id, "rfnd_123")
        mock_client.payment.refund.assert_called_once_with(
            "pay_abc",
            {"amount": 150000, "notes": {"reason": "Order cancelled before capture"}},
        )


# ─────────────────────────────────────────────────────────────────────────
# Layer 1b: PineLabsProvider — construction/config-gating + webhook
# signature verification. The signature scheme here is fully confirmed,
# not guessed: cross-checked byte-for-byte against the official
# `pinelabs webhooks sign` CLI command's real output on 2026-09-08 (see
# pinelabs_provider.py's own docstring). create_intent itself (the real
# SDK call) isn't exercised here -- it was verified live against Pine
# Labs' actual UAT sandbox instead of being mockable in a meaningful way
# (mocking the real `pinelabs` package's internals would just test the
# mock, not the integration).
# ─────────────────────────────────────────────────────────────────────────

def _sign_pinelabs_webhook(secret_b64: str, webhook_id: str, timestamp: str, body: bytes) -> str:
    """Mirrors pinelabs_provider.py's own verification formula exactly --
    used here only to construct valid test fixtures, confirmed correct
    against the real `pinelabs webhooks sign` CLI output separately."""
    import base64 as b64
    signed_content = f"{webhook_id}.{timestamp}.{body.decode()}"
    digest = hmac.new(b64.b64decode(secret_b64), signed_content.encode(), hashlib.sha256).digest()
    return f"v1,{b64.b64encode(digest).decode()}"


class TestPineLabsProvider(unittest.IsolatedAsyncioTestCase):
    _ENV = {
        "PINELABS_CLIENT_ID": "test-client-id",
        "PINELABS_CLIENT_SECRET": "test-secret",
        "PINELABS_BASE_URL": "https://example.test",
    }
    _WEBHOOK_SECRET = "dGVzdC1zZWNyZXQ="  # base64("test-secret"), matches the real CLI-verified example

    async def test_missing_client_config_raises_503(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(HTTPException) as ctx:
                PineLabsProvider()
            self.assertEqual(ctx.exception.status_code, 503)

    async def test_constructs_with_client_config_alone_webhook_secret_optional(self):
        # create_intent doesn't need PINELABS_WEBHOOK_SECRET at all --
        # construction must succeed without it (same separation as
        # RazorpayProvider, which only checks its webhook secret inside
        # parse_webhook, not __init__).
        from app.services.payments.pinelabs_provider import PineLabsProvider
        with patch.dict("os.environ", self._ENV, clear=True):
            provider = PineLabsProvider()
            self.assertEqual(provider.name, "pinelabs")

    async def test_parse_webhook_without_secret_configured_raises_503(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        with patch.dict("os.environ", self._ENV, clear=True):
            provider = PineLabsProvider()
            with self.assertRaises(HTTPException) as ctx:
                await provider.parse_webhook(b"{}", Headers({}))
            self.assertEqual(ctx.exception.status_code, 503)

    async def test_missing_signature_headers_raises_400(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        env = {**self._ENV, "PINELABS_WEBHOOK_SECRET": self._WEBHOOK_SECRET}
        with patch.dict("os.environ", env, clear=True):
            provider = PineLabsProvider()
            with self.assertRaises(HTTPException) as ctx:
                await provider.parse_webhook(b'{"id":"evt_1"}', Headers({}))
            self.assertEqual(ctx.exception.status_code, 400)

    async def test_wrong_signature_raises_400(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        env = {**self._ENV, "PINELABS_WEBHOOK_SECRET": self._WEBHOOK_SECRET}
        with patch.dict("os.environ", env, clear=True):
            provider = PineLabsProvider()
            body = b'{"id":"evt_1","type":"payment.captured","data":{"order_id":"ord_1"}}'
            headers = Headers({"webhook-id": "evt_1", "webhook-timestamp": "1700000000", "webhook-signature": "v1,not-the-real-signature"})
            with self.assertRaises(HTTPException) as ctx:
                await provider.parse_webhook(body, headers)
            self.assertEqual(ctx.exception.status_code, 400)

    async def test_valid_captured_event_matches_the_real_cli_verified_signature(self):
        # This exact (secret, webhook-id, timestamp, body) combination's
        # expected signature was cross-checked against real
        # `pinelabs webhooks sign` CLI output on 2026-09-08 -- see this
        # module's own docstring. Not just internally self-consistent.
        from app.services.payments.pinelabs_provider import PineLabsProvider
        env = {**self._ENV, "PINELABS_WEBHOOK_SECRET": self._WEBHOOK_SECRET}
        with patch.dict("os.environ", env, clear=True):
            provider = PineLabsProvider()
            body = b'{"id":"evt_test","data":{"order_id":"ord_abc"}}'
            sig = _sign_pinelabs_webhook(self._WEBHOOK_SECRET, "evt_test", "1700000000", body)
            self.assertEqual(sig, "v1,x0sXSoNvur41MHku5tpQAakreig9G0GUzCNix2dpySE=")  # the real CLI's own output

            # This fixture has no "type" field (mirrors the docs' own
            # --raw trigger example, which also omitted it) -- must be
            # treated as ignored, not crash, since _extract_event_type
            # defensively returns "" rather than raising on a missing key.
            outcome = await provider.parse_webhook(
                body, Headers({"webhook-id": "evt_test", "webhook-timestamp": "1700000000", "webhook-signature": sig})
            )
            self.assertEqual(outcome.result, "ignored")

    async def test_captured_event_with_type_field_parses_correctly(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        env = {**self._ENV, "PINELABS_WEBHOOK_SECRET": self._WEBHOOK_SECRET}
        with patch.dict("os.environ", env, clear=True):
            provider = PineLabsProvider()
            body = b'{"id":"evt_2","type":"payment.captured","data":{"order_id":"ord_xyz"}}'
            sig = _sign_pinelabs_webhook(self._WEBHOOK_SECRET, "evt_2", "1700000001", body)

            outcome = await provider.parse_webhook(
                body, Headers({"webhook-id": "evt_2", "webhook-timestamp": "1700000001", "webhook-signature": sig})
            )

        self.assertEqual(outcome, WebhookOutcome(intent_id="ord_xyz", event_id="evt_2", result="captured"))

    async def test_failed_event_parses_correctly(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        env = {**self._ENV, "PINELABS_WEBHOOK_SECRET": self._WEBHOOK_SECRET}
        with patch.dict("os.environ", env, clear=True):
            provider = PineLabsProvider()
            body = b'{"id":"evt_3","type":"payment.failed","data":{"order_id":"ord_xyz"}}'
            sig = _sign_pinelabs_webhook(self._WEBHOOK_SECRET, "evt_3", "1700000002", body)

            outcome = await provider.parse_webhook(
                body, Headers({"webhook-id": "evt_3", "webhook-timestamp": "1700000002", "webhook-signature": sig})
            )

        self.assertEqual(outcome.result, "failed")

    async def test_unrecognized_event_type_is_ignored(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider
        env = {**self._ENV, "PINELABS_WEBHOOK_SECRET": self._WEBHOOK_SECRET}
        with patch.dict("os.environ", env, clear=True):
            provider = PineLabsProvider()
            body = b'{"id":"evt_4","type":"payment.authorized","data":{"order_id":"ord_xyz"}}'
            sig = _sign_pinelabs_webhook(self._WEBHOOK_SECRET, "evt_4", "1700000003", body)

            outcome = await provider.parse_webhook(
                body, Headers({"webhook-id": "evt_4", "webhook-timestamp": "1700000003", "webhook-signature": sig})
            )

        self.assertEqual(outcome.result, "ignored")

    async def test_pinelabs_is_intent_captured_and_close_intent(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider

        mock_sdk = MagicMock()
        mock_sdk.orders.get_order_by_id = AsyncMock(
            return_value=SimpleNamespace(data=SimpleNamespace(status="PROCESSED", payments=[]))
        )
        with patch.dict("os.environ", self._ENV, clear=True), \
             patch.object(PineLabsProvider, "_get_access_token", AsyncMock(return_value="tok")), \
             patch("app.services.payments.pinelabs_provider.AsyncPinelabsApi", return_value=mock_sdk):
            provider = PineLabsProvider()
            self.assertTrue(await provider.is_intent_captured("pl_ord_1"))

            mock_sdk.orders.get_order_by_id = AsyncMock(
                return_value=SimpleNamespace(
                    data=SimpleNamespace(
                        status="PENDING",
                        payments=[SimpleNamespace(status="CAPTURED")],
                    )
                )
            )
            self.assertTrue(await provider.is_intent_captured("pl_ord_2"))

            mock_sdk.orders.get_order_by_id = AsyncMock(
                return_value=SimpleNamespace(
                    data=SimpleNamespace(status="PENDING", payments=[SimpleNamespace(status="PENDING")])
                )
            )
            self.assertFalse(await provider.is_intent_captured("pl_ord_3"))
            self.assertFalse(await provider.close_intent("pl_ord_3"))

            mock_sdk.orders.get_order_by_id = AsyncMock(side_effect=RuntimeError("pinelabs down"))
            with self.assertRaises(HTTPException) as ctx:
                await provider.is_intent_captured("pl_ord_4")
            self.assertEqual(ctx.exception.status_code, 502)

    async def test_pinelabs_refund_payment_calls_refunds_sdk(self):
        from app.services.payments.pinelabs_provider import PineLabsProvider

        mock_sdk = MagicMock()
        mock_sdk.refunds.create_refund = AsyncMock(
            return_value=SimpleNamespace(data=SimpleNamespace(order_id="pl_rfnd_1"))
        )
        with patch.dict("os.environ", self._ENV, clear=True), \
             patch.object(PineLabsProvider, "_get_access_token", AsyncMock(return_value="tok")), \
             patch("app.services.payments.pinelabs_provider.AsyncPinelabsApi", return_value=mock_sdk):
            provider = PineLabsProvider()
            refund_id = await provider.refund_payment(
                intent_id="pl_ord_1", amount_paise=125000, reason="Order cancelled"
            )
        self.assertEqual(refund_id, "pl_rfnd_1")
        mock_sdk.refunds.create_refund.assert_awaited_once()


# ─────────────────────────────────────────────────────────────────────────
# Layer 2: service.py's orchestration, against a fake in-memory provider.
# ─────────────────────────────────────────────────────────────────────────

class FakeProvider(PaymentProvider):
    """A minimal, real PaymentProvider implementation for exercising
    service.py's DB/dedupe logic without any gateway involved at all."""
    name = "fake"

    def __init__(self, intent: Optional[PaymentIntent] = None, outcome: Optional[WebhookOutcome] = None, reusable: bool = True):
        self._intent = intent
        self._outcome = outcome
        self._reusable = reusable

    async def create_intent(self, *, order_id: str, amount_paise: int, receipt: str) -> PaymentIntent:
        return self._intent or PaymentIntent(intent_id="fake_intent_1", amount_paise=amount_paise, currency="INR")

    async def reuse_intent(self, intent_id: str, *, amount_paise: int) -> Optional[PaymentIntent]:
        if not self._reusable:
            return None
        return PaymentIntent(intent_id=intent_id, amount_paise=amount_paise, currency="INR")

    async def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> WebhookOutcome:
        return self._outcome or WebhookOutcome(intent_id="fake_intent_1", event_id="evt_1", result="captured")


class TestCreatePaymentIntentOrchestration(unittest.IsolatedAsyncioTestCase):
    async def test_persists_pending_payment_row_under_the_providers_own_name(self):
        order = make_mock_order()
        fake = FakeProvider(intent=PaymentIntent(intent_id="fake_1", amount_paise=150000, currency="INR"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.payment.update_many = AsyncMock(return_value=0)  # expiry of abandoned checkouts (#481)
            mock_db.payment.find_first = AsyncMock(return_value=None)
            mock_db.payment.find_many = AsyncMock(return_value=[])
            mock_db.payment.create = AsyncMock()

            result = await create_payment_intent("order-1")

            self.assertEqual(result["intentId"], "fake_1")
            self.assertEqual(result["orderNumber"], "FW-TEST1")
            created_data = mock_db.payment.create.call_args.kwargs["data"]
            self.assertEqual(created_data["gateway"], "fake")
            self.assertEqual(created_data["status"], "pending")

    async def test_gateway_repeating_an_intent_id_for_the_same_order_reuses_the_row(self):
        # #449 M5: payments is unique on (gateway, intentId). A gateway that
        # returns the same order id again must not turn checkout into a 500.
        from prisma.errors import UniqueViolationError
        order = make_mock_order()
        fake = FakeProvider(intent=PaymentIntent(intent_id="same_1", amount_paise=150000, currency="INR"))
        dup = UniqueViolationError({"user_facing_error": {"message": "Unique constraint failed", "error_code": "P2002"}})
        with patch("app.services.payments.service.db") as mock_db,              patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.payment.find_many = AsyncMock(return_value=[])
            mock_db.payment.find_first = AsyncMock(side_effect=[None, MagicMock(orderId=order.id)])
            mock_db.payment.create = AsyncMock(side_effect=dup)
            result = await create_payment_intent("order-1")
        self.assertEqual(result["intentId"], "same_1")

    async def test_gateway_intent_id_already_on_another_order_is_502(self):
        from prisma.errors import UniqueViolationError
        order = make_mock_order()
        fake = FakeProvider(intent=PaymentIntent(intent_id="same_1", amount_paise=150000, currency="INR"))
        dup = UniqueViolationError({"user_facing_error": {"message": "Unique constraint failed", "error_code": "P2002"}})
        with patch("app.services.payments.service.db") as mock_db,              patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.payment.find_many = AsyncMock(return_value=[])
            mock_db.payment.find_first = AsyncMock(side_effect=[None, MagicMock(orderId="someone-else")])
            mock_db.payment.create = AsyncMock(side_effect=dup)
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("order-1")
        self.assertEqual(ctx.exception.status_code, 502)

    async def test_a_502_hands_a_claimed_order_back_to_quote_approved(self):
        # No payment row was saved, so the order must not stay in pending_payment.
        from prisma.errors import UniqueViolationError
        order = make_mock_order(status="quote_approved")
        fake = FakeProvider(intent=PaymentIntent(intent_id="same_1", amount_paise=150000, currency="INR"))
        dup = UniqueViolationError({"user_facing_error": {"message": "Unique constraint failed", "error_code": "P2002"}})
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.order.update_many = AsyncMock(return_value=1)
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.payment.find_many = AsyncMock(return_value=[])
            mock_db.payment.find_first = AsyncMock(side_effect=[None, MagicMock(orderId="someone-else")])
            mock_db.payment.create = AsyncMock(side_effect=dup)
            with self.assertRaises(HTTPException):
                await create_payment_intent("order-1")
        self.assertEqual(mock_db.order.update_many.await_args_list[-1].kwargs,
                         {"where": {"id": order.id, "status": "pending_payment"}, "data": {"status": "quote_approved"}})

    async def test_missing_order_raises_404(self):
        with patch("app.services.payments.service.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=None)
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("does-not-exist")
            self.assertEqual(ctx.exception.status_code, 404)

    async def test_paid_order_cannot_create_payment_intent(self):
        order = make_mock_order(status="paid")
        with patch("app.services.payments.service.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("order-1")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("no longer pending payment", ctx.exception.detail)

    async def test_non_pending_payment_order_cannot_create_payment_intent(self):
        order = make_mock_order(status="cancelled")
        with patch("app.services.payments.service.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("order-1")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("no longer pending payment", ctx.exception.detail)

    async def test_a_refused_guard_hands_the_claimed_order_back_to_quote_approved(self):
        """The open-checkout guard (502 timeout, or a fresh unclosable intent)
        must not leave an accepted quote stuck in pending_payment."""
        order = make_mock_order(status="quote_approved")
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=FakeProvider()), \
             patch("app.services.payments.service._reuse_or_guard_existing_intents",
                   AsyncMock(side_effect=HTTPException(status_code=502, detail="gateway timed out"))):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.order.update_many = AsyncMock(return_value=1)
            mock_db.payment.create = AsyncMock()
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("order-1")
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertEqual(mock_db.order.update_many.await_args_list[-1].kwargs,
                         {"where": {"id": order.id, "status": "pending_payment"}, "data": {"status": "quote_approved"}})
        mock_db.payment.create.assert_not_called()

    async def test_a_paid_order_blocks_a_new_payment_intent(self):
        from datetime import datetime, timezone
        order = make_mock_order(status="pending_payment")
        order.paidAt = datetime(2026, 12, 4, tzinfo=timezone.utc)
        with patch("app.services.payments.service.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.payment.create = AsyncMock()
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("order-1")
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("has already been paid", ctx.exception.detail)
            mock_db.payment.create.assert_not_called()

    async def test_a_refund_flagged_capture_does_not_stop_paying_the_current_quote(self):
        """#489: an old checkout captured after a re-quote is flagged for a
        refund and leaves paidAt unset; the customer can still pay the new
        quote (it used to be a 409 'already paid' on the stray succeeded row)."""
        order = make_mock_order(status="quote_approved")
        fake = FakeProvider(intent=PaymentIntent(intent_id="intent_new", amount_paise=150000, currency="INR"))
        flagged = MagicMock(id="pay-old", status="succeeded", amount=100000)

        def find_first(**kwargs):
            # Only a succeeded-row lookup would find the flagged payment.
            return flagged if kwargs.get("where", {}).get("status") == "succeeded" else None

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.order.update_many = AsyncMock(return_value=1)
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.payment.find_first = AsyncMock(side_effect=find_first)
            mock_db.payment.find_many = AsyncMock(return_value=[])
            mock_db.payment.create = AsyncMock(return_value=MagicMock(id="pay-new"))
            result = await create_payment_intent("order-1")
        self.assertEqual(result["intentId"], "intent_new")

    async def test_existing_pending_payment_reuses_intent_without_duplicate_gateway_order(self):
        order = make_mock_order(status="pending_payment")
        pending_payment = MagicMock(id="p-existing", intentId="existing_intent_999", amount=150000, gateway="fake")
        fake = FakeProvider()
        fake.create_intent = AsyncMock()
        fake.reuse_intent = AsyncMock(return_value=PaymentIntent(
            intent_id="existing_intent_999", amount_paise=150000, currency="INR"
        ))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.payment.update_many = AsyncMock(return_value=0)  # expiry of abandoned checkouts (#481)
            mock_db.payment.find_first = AsyncMock(side_effect=[pending_payment])
            mock_db.payment.create = AsyncMock()

            result = await create_payment_intent("order-1")

            self.assertEqual(result["intentId"], "existing_intent_999")
            self.assertEqual(result["amount"], 150000)
            fake.create_intent.assert_not_called()
            mock_db.payment.create.assert_not_called()

    async def test_normal_pending_payment_retry_succeeds(self):
        order = make_mock_order(status="pending_payment")
        fake = FakeProvider(intent=PaymentIntent(intent_id="new_intent_1", amount_paise=150000, currency="INR"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.payment.update_many = AsyncMock(return_value=0)  # expiry of abandoned checkouts (#481)
            mock_db.payment.find_first = AsyncMock(return_value=None)
            mock_db.payment.find_many = AsyncMock(return_value=[])
            mock_db.payment.create = AsyncMock()

            result = await create_payment_intent("order-1")

            self.assertEqual(result["intentId"], "new_intent_1")
            self.assertEqual(result["amount"], 150000)

    # --- #265 (issue #208) duplicate-intent guards, restored. The "already
    # paid?" check reads order.paidAt (#503), so find_first is only the
    # reuse lookups.

    def _db(self, mock_db, order, find_first):
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.payment.find_first = AsyncMock(side_effect=list(find_first))
        mock_db.payment.find_many = AsyncMock(return_value=[])
        mock_db.payment.create = AsyncMock(return_value=MagicMock(id="pay-new"))
        mock_db.payment.delete = AsyncMock()
        mock_db.payment.update = AsyncMock()
        mock_db.payment.update_many = AsyncMock(return_value=0)  # expiry of abandoned checkouts (#481)

    async def test_retry_reuses_open_intent_without_a_new_row(self):
        order = make_mock_order()
        existing = MagicMock(id="pay-old", intentId="intent_old")
        fake = FakeProvider(intent=PaymentIntent(intent_id="intent_new", amount_paise=150000, currency="INR"))
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            self._db(mock_db, order, [existing])
            result = await create_payment_intent("order-1")

        self.assertEqual(result["intentId"], "intent_old")
        mock_db.payment.create.assert_not_awaited()
        # Only same-gateway, same-amount, within-TTL intents are reusable.
        where = mock_db.payment.find_first.await_args.kwargs["where"]
        for key, val in {"orderId": order.id, "status": "pending", "gateway": "fake", "amount": 150000}.items():
            self.assertEqual(where[key], val)
        self.assertIn("gte", where["createdAt"])

    async def test_non_reusable_gateway_keeps_old_row_so_its_webhook_still_matches(self):
        # A redirect gateway (Pine Labs) can't re-open an old link. The old
        # row must stay untouched: a customer paying through that link later
        # sends a webhook for the OLD intent id, which must still find a row.
        order = make_mock_order()
        existing = MagicMock(id="pay-old", intentId="intent_old")
        fake = FakeProvider(intent=PaymentIntent(intent_id="intent_new", amount_paise=150000, currency="INR"), reusable=False)
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            self._db(mock_db, order, [existing, existing])
            result = await create_payment_intent("order-1")

        self.assertEqual(result["intentId"], "intent_new")
        self.assertEqual(mock_db.payment.create.await_args.kwargs["data"]["intentId"], "intent_new")
        mock_db.payment.update.assert_not_awaited()
        mock_db.payment.delete.assert_not_awaited()

    async def test_concurrent_loser_drops_its_row_and_returns_the_oldest(self):
        order = make_mock_order()
        winner = MagicMock(id="pay-winner", intentId="intent_winner")
        fake = FakeProvider(intent=PaymentIntent(intent_id="intent_loser", amount_paise=150000, currency="INR"))
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            # Misses the pre-check, then sees the other request's older row.
            self._db(mock_db, order, [None, winner])
            result = await create_payment_intent("order-1")

        self.assertEqual(result["intentId"], "intent_winner")
        mock_db.payment.delete.assert_awaited_once_with(where={"id": "pay-new"})

    async def test_concurrent_winner_keeps_its_own_row(self):
        order = make_mock_order()
        fake = FakeProvider(intent=PaymentIntent(intent_id="intent_mine", amount_paise=150000, currency="INR"))
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            self._db(mock_db, order, [None, MagicMock(id="pay-new", intentId="intent_mine")])
            result = await create_payment_intent("order-1")

        self.assertEqual(result["intentId"], "intent_mine")
        mock_db.payment.delete.assert_not_awaited()


class TestAcceptedQuoteIsPayable(unittest.IsolatedAsyncioTestCase):
    """2026-10-16 flow review: accepting a staff quote leaves the order at
    quote_approved, and Pay used to be a 409 there."""

    async def test_an_accepted_quote_becomes_pending_payment_and_gets_an_intent(self):
        order = make_mock_order(status="quote_approved")
        with patch("app.services.payments.service.db") as mock_db,              patch("app.services.payments.service.get_provider", return_value=FakeProvider()):
            # After the claim the order reads pending_payment, as the database would.
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.order.update_many = AsyncMock(return_value=1)
            mock_db.payment.find_first = AsyncMock(return_value=None)
            mock_db.payment.find_many = AsyncMock(return_value=[])
            mock_db.payment.create = AsyncMock()
            mock_db.payment.update_many = AsyncMock(return_value=0)
            result = await create_payment_intent("order-1")
        mock_db.order.update_many.assert_awaited_once_with(
            where={"id": order.id, "status": "quote_approved"}, data={"status": "pending_payment"})
        self.assertTrue(result["intentId"])

    async def test_an_already_paid_accepted_quote_is_not_reopened(self):
        from datetime import datetime, timezone
        order = make_mock_order(status="quote_approved")
        order.paidAt = datetime(2026, 12, 4, tzinfo=timezone.utc)
        with patch("app.services.payments.service.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.order.update_many = AsyncMock()
            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("order-1")
        self.assertIn("already been paid", ctx.exception.detail)
        mock_db.order.update_many.assert_not_awaited()


def _in_one_tx(mock_db):
    """handle_webhook writes through db.tx(); the transaction is the same mock."""
    mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=mock_db)
    mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
    mock_db.query_raw = AsyncMock(return_value=[])  # the webhook's order lock
    # The webhook reads the order it locked; a test sets its own to change it.
    mock_db.order.find_unique = AsyncMock(return_value=make_mock_order())
    mock_db.activitylog.find_many = AsyncMock(return_value=[])  # no refund flags
    mock_db.notificationevent.find_unique = AsyncMock(return_value=None)
    mock_db.notificationevent.create = AsyncMock(return_value=MagicMock(id="evt-notif-1"))


class TestHandleWebhookOrchestration(unittest.IsolatedAsyncioTestCase):
    async def test_captured_outcome_transitions_order_to_paid_exactly_once(self):
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_1", result="captured"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=1)
            _in_one_tx(mock_db)

            await handle_webhook("fake", b"{}", Headers({}))

            mock_db.payment.update.assert_called_once_with(
                where={"id": "payment-1"}, data={"status": "succeeded", "eventId": "evt_1"}
            )
            mock_db.tx.assert_called_once()
            status_flip, paid_at = mock_db.order.update_many.await_args_list
            # The status moves only from pending_payment ...
            self.assertEqual(status_flip.kwargs, {"where": {"id": "order-1", "status": {"in": ["pending_payment"]}},
                                                  "data": {"status": "paid"}})
            # ... and paidAt is recorded once, because this money paid for it (#503).
            self.assertEqual(paid_at.kwargs["where"], {"id": "order-1", "paidAt": None})
            self.assertIsNotNone(paid_at.kwargs["data"]["paidAt"].tzinfo)

    async def test_a_concurrent_redelivery_that_lost_the_event_id_race_is_a_no_op(self):
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_1", result="captured"))

        with patch("app.services.payments.service.db") as mock_db,              patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock(side_effect=Exception("Unique constraint failed on the fields: (`eventId`)"))
            mock_db.order.update_many = AsyncMock()
            _in_one_tx(mock_db)

            await handle_webhook("fake", b"{}", Headers({}))

            mock_db.order.update_many.assert_not_called()

    async def test_replayed_event_is_a_no_op(self):
        payment = MagicMock(id="payment-1", orderId="order-1", eventId="evt_1")  # already processed
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_1", result="captured"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock()
            _in_one_tx(mock_db)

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
            mock_db.payment.update_many = AsyncMock(return_value=1)
            mock_db.order.update_many = AsyncMock()
            _in_one_tx(mock_db)

            await handle_webhook("fake", b"{}", Headers({}))

            # Never over a capture (#548).
            mock_db.payment.update_many.assert_called_once_with(
                where={"id": "payment-1", "status": {"not": "succeeded"}},
                data={"status": "failed", "eventId": "evt_1"},
            )
            mock_db.payment.update.assert_not_called()
            mock_db.order.update_many.assert_not_called()

    async def test_a_late_failed_attempt_never_overwrites_a_capture_548(self):
        """Attempt 2 was captured; attempt 1's payment.failed arrives after it.
        A stateful row: the guarded write leaves it succeeded."""
        row = {"id": "payment-1", "status": "succeeded", "eventId": "evt_capture"}
        payment = MagicMock(id="payment-1", orderId="order-1", eventId="evt_capture", status="succeeded")
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_fail_1", result="failed"))

        def matches(where):
            for k, v in where.items():
                if isinstance(v, dict) and "not" in v:
                    if row[k] == v["not"]:
                        return False
                elif row[k] != v:
                    return False
            return True

        async def update_many(where, data):
            if matches(where):
                row.update(data)
                return 1
            return 0

        async def update(where, data):
            row.update(data)
            return row

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock(side_effect=update)
            mock_db.payment.update_many = AsyncMock(side_effect=update_many)
            mock_db.order.update_many = AsyncMock()
            _in_one_tx(mock_db)

            await handle_webhook("fake", b"{}", Headers({}))

        self.assertEqual(row["status"], "succeeded")
        mock_db.order.update_many.assert_not_called()

    async def test_unmatched_intent_id_is_a_no_op(self):
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="no-such-intent", event_id="evt_1", result="captured"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=None)
            mock_db.payment.update = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

            mock_db.payment.update.assert_not_called()

    async def test_late_captured_webhook_after_quote_decline_reconciles_to_paid(self):
        from datetime import datetime, timezone
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_1", amount=150000, eventId=None)
        fake = FakeProvider(
            outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_late", result="captured", amount_paise=150000)
        )
        declined_order = make_mock_order(status="placed")
        declined_order.totalAmountPaise = 150000
        decline_log = SimpleNamespace(details={"quoteLineIds": ["q-curr"]})
        curr_line = SimpleNamespace(
            id="q-curr", status="rejected", sentAt=datetime.now(timezone.utc), calculatedPrice=1271.19
        )

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(side_effect=[1, 1])
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=declined_order)
            mock_db.activitylog.find_first = AsyncMock(return_value=decline_log)
            mock_db.quotelineitem.find_many = AsyncMock(side_effect=[[], [curr_line]])
            mock_db.quotelineitem.update_many = AsyncMock(return_value=1)
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

            # placed -> paid, then its paidAt.
            self.assertEqual(mock_db.order.update_many.await_count, 2)
            self.assertEqual(
                mock_db.order.update_many.await_args_list[0].kwargs["where"],
                {"id": "order-1", "status": {"in": ["placed"]}},
            )
            self.assertIn("paidAt", mock_db.order.update_many.await_args_list[1].kwargs["data"])
            mock_db.tx.assert_called_once()
            # Only the exact declined line IDs from this decline log are fetched and restored.
            self.assertEqual(
                mock_db.quotelineitem.find_many.await_args_list[1].kwargs["where"],
                {"id": {"in": ["q-curr"]}, "orderId": "order-1"},
            )
            self.assertEqual(
                mock_db.quotelineitem.update_many.await_args.kwargs["where"],
                {"id": {"in": ["q-curr"]}, "orderId": "order-1", "status": "rejected"},
            )
            mock_db.activitylog.create.assert_awaited_once()
            self.assertEqual(mock_db.activitylog.create.await_args.kwargs["data"]["action"], "late_payment_captured_after_decline")

    async def test_decline_then_quote_resend_then_old_checkout_capture_does_not_mark_paid(self):
        """Regression: decline -> quote re-send -> payment through the old checkout
        must NOT mark the order paid while its quote lines remain 'sent'."""
        from datetime import datetime, timezone
        payment = MagicMock(id="payment-old", orderId="order-1", intentId="fake_old", amount=150000, eventId=None)
        fake = FakeProvider(
            outcome=WebhookOutcome(
                intent_id="fake_old", event_id="evt_old_after_resend", result="captured",
                amount_paise=150000, gateway_payment_id="pay_old_1",
            )
        )
        order_after_resend = make_mock_order(status="placed")
        order_after_resend.totalAmountPaise = 150000
        resent_line = SimpleNamespace(
            id="q-resent", status="sent", sentAt=datetime.now(timezone.utc), calculatedPrice=1271.19
        )
        staff_alert = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", staff_alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=order_after_resend)
            mock_db.quotelineitem.find_many = AsyncMock(return_value=[resent_line])
            mock_db.quotelineitem.update_many = AsyncMock()
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        # The order isn't written at all: no placed -> paid and no paidAt, so
        # it doesn't read as paid (#503).
        mock_db.order.update_many.assert_not_awaited()
        mock_db.quotelineitem.update_many.assert_not_awaited()
        log_data = mock_db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["action"], "payment_reconciliation_required")
        self.assertEqual(log_data["details"].data["reason"], "late_capture_after_quote_resend")
        self.assertTrue(log_data["details"].data["refundRequired"])
        staff_alert.assert_awaited_once()

    async def test_late_captured_webhook_on_cancelled_order_flags_manual_refund_without_auto_refund(self):
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="rzp_open_1", amount=150000, eventId=None)
        fake = FakeProvider(
            outcome=WebhookOutcome(
                intent_id="rzp_open_1", event_id="evt_cancel_late", result="captured",
                amount_paise=150000, gateway_payment_id="pay_rzp_1",
            )
        )
        fake.refund_payment = AsyncMock(return_value="rfnd_auto_1")
        cancelled_order = make_mock_order(status="cancelled")
        cancelled_order.totalAmountPaise = 150000
        staff_alert = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", staff_alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=cancelled_order)
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        fake.refund_payment.assert_not_awaited()
        for call in mock_db.order.update_many.await_args_list:
            self.assertNotIn("paidAt", call.kwargs["data"])
        log_data = mock_db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["action"], "payment_reconciliation_required")
        self.assertEqual(log_data["details"].data["reason"], "late_capture_after_cancel")
        self.assertTrue(log_data["details"].data["refundRequired"])
        staff_alert.assert_awaited_once()
        self.assertIn("ACTION REQUIRED", staff_alert.await_args.kwargs["subject"])

    async def test_duplicate_capture_on_paid_order_flags_reconciliation_without_duplicates(self):
        payment = MagicMock(id="payment-2", orderId="order-1", intentId="rzp_dup_1", amount=150000, eventId=None)
        fake = FakeProvider(
            outcome=WebhookOutcome(
                intent_id="rzp_dup_1", event_id="evt_dup_1", result="captured",
                amount_paise=150000, gateway_payment_id="pay_dup_1",
            )
        )
        paid_order = make_mock_order(status="paid")
        paid_order.totalAmountPaise = 150000
        staff_alert = AsyncMock()

        first_payment = MagicMock(id="payment-1", orderId="order-1", status="succeeded")

        def find_first(**kwargs):
            # The webhook's lookup by intent, then the "another succeeded payment?" check.
            return first_payment if "id" in kwargs["where"] else payment

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", staff_alert):
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.payment.find_first = AsyncMock(side_effect=find_first)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=paid_order)
            # Stateful like the DB: lookups see the flags created so far.
            logs = []
            mock_db.activitylog.find_many = AsyncMock(side_effect=lambda **k: list(logs))
            mock_db.activitylog.create = AsyncMock(
                side_effect=lambda data: logs.append(SimpleNamespace(details=data["details"].data))
            )

            await handle_webhook("fake", b"{}", Headers({}))
            await handle_webhook("fake", b"{}", Headers({}))

        mock_db.activitylog.create.assert_awaited_once()
        log_data = mock_db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["action"], "payment_reconciliation_required")
        self.assertEqual(log_data["details"].data["reason"], "duplicate_capture_on_paid_order")
        staff_alert.assert_awaited_once()

    async def test_late_captured_webhook_amount_mismatch_alerts_staff_without_marking_paid(self):
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_old", amount=100000, eventId=None)
        fake = FakeProvider(
            outcome=WebhookOutcome(intent_id="fake_old", event_id="evt_mismatch", result="captured", amount_paise=100000)
        )
        requoted_order = make_mock_order(status="placed")
        requoted_order.totalAmountPaise = 200000
        staff_alert = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", staff_alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=requoted_order)
            mock_db.quotelineitem.update_many = AsyncMock()
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        # The order isn't written at all: no placed -> paid and no paidAt, so
        # it doesn't read as paid (#503).
        mock_db.order.update_many.assert_not_awaited()
        mock_db.quotelineitem.update_many.assert_not_awaited()
        log_data = mock_db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["action"], "payment_reconciliation_required")
        self.assertEqual(log_data["details"].data["reason"], "late_capture_amount_mismatch")
        staff_alert.assert_awaited_once()
        self.assertIn("mismatch", staff_alert.await_args.kwargs["subject"].lower())

    async def test_resent_quote_blocks_second_intent_when_fresh_old_intent_cannot_close(self):
        from datetime import datetime, timezone
        order = make_mock_order(status="quote_approved")
        order.totalAmountPaise = 200000
        fresh_old = MagicMock(
            id="pay-old", gateway="fake", intentId="intent_old", amount=150000, status="pending",
            createdAt=datetime.now(timezone.utc),
        )
        fake = FakeProvider()
        fake.is_intent_captured = AsyncMock(return_value=False)
        fake.close_intent = AsyncMock(return_value=False)

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.order.update_many = AsyncMock()
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.payment.find_first = AsyncMock(side_effect=[None, None])
            mock_db.payment.find_many = AsyncMock(return_value=[fresh_old])
            mock_db.payment.create = AsyncMock()

            with self.assertRaises(HTTPException) as ctx:
                await create_payment_intent("order-1")

        self.assertEqual(ctx.exception.status_code, 409)
        mock_db.payment.create.assert_not_awaited()

    async def test_capture_on_a_pending_order_skips_the_late_capture_rules(self):
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_ok", result="captured"))
        late = AsyncMock(return_value=[])

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._settle_late_capture", late):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(side_effect=[1, 1])
            _in_one_tx(mock_db)

            await handle_webhook("fake", b"{}", Headers({}))

        late.assert_not_awaited()

    async def test_late_capture_is_decided_inside_the_transaction_and_alerts_after_commit(self):
        """#489 + #503: the late-capture decision writes with the webhook's
        transaction client; only the staff email waits for the commit."""
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        outcome = WebhookOutcome(intent_id="fake_1", event_id="evt_late2", result="captured")
        fake = FakeProvider(outcome=outcome)
        events = []
        late = AsyncMock(side_effect=lambda *a, **k: events.append("decide") or [("subj", "body")])
        alert = AsyncMock(side_effect=lambda **k: events.append("alert"))

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._settle_late_capture", late), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=make_mock_order(status="cancelled"))
            mock_db.tx.return_value.__aexit__ = AsyncMock(
                side_effect=lambda *a: events.append("commit") or False
            )

            await handle_webhook("fake", b"{}", Headers({}))

        # Called with the transaction client (the same mock here).
        late.assert_awaited_once_with(mock_db, fake, payment, outcome)
        self.assertEqual(events, ["decide", "commit", "alert"])
        alert.assert_awaited_once_with(subject="subj", body="body")

    async def test_a_failing_late_capture_rolls_back_so_the_gateway_retry_runs_it_again(self):
        """A DB error while deciding a late capture must not leave the event
        claimed: it raises out of the transaction (rolled back, the route 500s)
        and no staff email goes out, so the gateway's retry handles it."""
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_x", result="captured"))
        late = AsyncMock(side_effect=RuntimeError("db went away"))
        alert = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._settle_late_capture", late), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=make_mock_order(status="cancelled"))

            with self.assertRaises(RuntimeError):
                await handle_webhook("fake", b"{}", Headers({}))

            # The transaction saw the exception, so it rolls back the eventId claim.
            exc_type = mock_db.tx.return_value.__aexit__.await_args.args[0]
            self.assertIs(exc_type, RuntimeError)
        alert.assert_not_awaited()

    async def test_failed_outcome_never_runs_the_late_capture_rules(self):
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_f", result="failed"))
        late = AsyncMock(return_value=[])

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._settle_late_capture", late):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.payment.update_many = AsyncMock(return_value=1)
            mock_db.order.update_many = AsyncMock()
            _in_one_tx(mock_db)

            await handle_webhook("fake", b"{}", Headers({}))

        late.assert_not_awaited()

    async def test_a_stale_checkout_is_marked_failed_only_while_pending_548(self):
        """Pay again after an old checkout lapsed: the old row is set failed only
        if still pending, so a capture that landed after the gateway check stays."""
        from datetime import datetime, timedelta, timezone
        order = make_mock_order(status="pending_payment", total_amount_paise=133800)
        old = MagicMock(id="pay-old", orderId="order-1", gateway="fake", intentId="intent_old",
                        status="pending", amount=133800, createdAt=datetime.now(timezone.utc) - timedelta(minutes=30))
        fake = FakeProvider(intent=PaymentIntent(intent_id="intent_new", amount_paise=133800, currency="INR"))
        fake.is_intent_captured = AsyncMock(return_value=False)
        fake.close_intent = AsyncMock(return_value=False)
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(return_value=order)
            mock_db.order.update_many = AsyncMock(return_value=1)
            mock_db.payment.find_first = AsyncMock(return_value=None)
            mock_db.payment.find_many = AsyncMock(return_value=[old])
            mock_db.payment.update = AsyncMock()
            mock_db.payment.update_many = AsyncMock(return_value=1)
            mock_db.payment.create = AsyncMock(return_value=MagicMock(id="pay-new"))
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await create_payment_intent("order-1")

        mock_db.payment.update_many.assert_any_await(
            where={"id": "pay-old", "status": "pending"}, data={"status": "failed"}
        )
        mock_db.payment.update.assert_not_called()

    async def _pay_again_while_the_old_checkout_is_captured(self, order_after):
        """The gateway check says not captured; the capture webhook commits
        before the old row is marked failed, so that write changes nothing."""
        from datetime import datetime, timedelta, timezone
        order = make_mock_order(status="pending_payment", total_amount_paise=133800)
        old = MagicMock(id="pay-old", orderId="order-1", gateway="fake", intentId="intent_old",
                        status="pending", amount=133800, createdAt=datetime.now(timezone.utc) - timedelta(minutes=30))
        fake = FakeProvider(intent=PaymentIntent(intent_id="intent_new", amount_paise=133800, currency="INR"))
        fake.is_intent_captured = AsyncMock(return_value=False)
        fake.close_intent = AsyncMock(return_value=False)
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.order.find_unique = AsyncMock(side_effect=[order, order_after, order_after])
            mock_db.order.update_many = AsyncMock(return_value=1)
            mock_db.payment.find_first = AsyncMock(return_value=None)
            mock_db.payment.find_many = AsyncMock(return_value=[old])
            mock_db.payment.update = AsyncMock()
            mock_db.payment.update_many = AsyncMock(return_value=0)  # no longer pending
            mock_db.payment.create = AsyncMock(return_value=MagicMock(id="pay-new"))
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()
            try:
                return await create_payment_intent("order-1"), mock_db
            except HTTPException as e:
                return e, mock_db

    async def test_pay_again_says_paid_when_the_old_checkout_was_just_captured_548(self):
        from datetime import datetime, timezone
        paid = make_mock_order(status="paid", total_amount_paise=133800)
        paid.paidAt = datetime.now(timezone.utc)
        result, mock_db = await self._pay_again_while_the_old_checkout_is_captured(paid)
        self.assertIsInstance(result, HTTPException)
        self.assertEqual(result.status_code, 409)
        self.assertIn("has already been paid", result.detail)
        mock_db.payment.create.assert_not_awaited()  # no second checkout

    async def test_pay_again_continues_when_the_old_capture_did_not_pay_the_order_548(self):
        """A capture for another total is flagged for refund: the order still
        needs paying, so a checkout for the current total opens."""
        unpaid = make_mock_order(status="pending_payment", total_amount_paise=133800)
        result, mock_db = await self._pay_again_while_the_old_checkout_is_captured(unpaid)
        self.assertEqual(result["intentId"], "intent_new")

    async def _own_payment_on_paid_order(self, *, payment_status_before):
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_1", amount=150000,
                            eventId=None, status=payment_status_before)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_own", result="captured",
                                                   amount_paise=150000))
        paid_order = make_mock_order(status="paid")
        alert = AsyncMock()

        def find_first(**kwargs):
            # The webhook's lookup by intent finds this payment; there is no
            # other succeeded payment on the order.
            return None if "id" in kwargs["where"] else payment

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.payment.find_first = AsyncMock(side_effect=find_first)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=paid_order)
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

            other_check = [c for c in mock_db.payment.find_first.await_args_list if "id" in c.kwargs["where"]]
            self.assertEqual(other_check[0].kwargs["where"],
                             {"orderId": "order-1", "status": "succeeded", "id": {"not_in": ["payment-1"]}})
            mock_db.activitylog.create.assert_not_awaited()
            # It's the order's own payment: paidAt is recorded if missing.
            self.assertIn("paidAt", mock_db.order.update_many.await_args_list[-1].kwargs["data"])
        alert.assert_not_awaited()

    async def test_webhook_after_the_gateway_probe_already_recorded_the_capture_is_not_a_duplicate(self):
        """The decline/pay probe found the capture first (row succeeded, order
        paid, no eventId). The real webhook must not tell staff to refund the
        customer's only payment."""
        await self._own_payment_on_paid_order(payment_status_before="succeeded")

    async def test_concurrent_redelivery_of_the_same_capture_is_not_a_duplicate(self):
        """Two deliveries of one event both pass the eventId pre-check; the
        second finds the order already paid by this same payment."""
        await self._own_payment_on_paid_order(payment_status_before="pending")

    async def test_a_refund_flagged_earlier_capture_is_not_another_payment(self):
        """#489: payment A (old checkout, after a re-quote) was flagged for a
        refund; the customer then paid B for the new quote and the order is
        paid (probe first, redelivery, or staff moved it on). B's webhook must
        not flag B as a duplicate: staff would be told to refund both."""
        payment = MagicMock(id="pay-B", orderId="order-1", intentId="fake_B", amount=150000, eventId=None)
        flagged_a = MagicMock(id="pay-A", orderId="order-1", status="succeeded")
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_B", event_id="evt_B", result="captured",
                                                   amount_paise=150000))
        alert = AsyncMock()
        flag_log = SimpleNamespace(details={"paymentId": "pay-A", "reason": "late_capture_after_quote_resend"})

        def find_first(**kwargs):
            where = kwargs["where"]
            if "id" not in where:
                return payment  # the webhook's lookup by intent
            # Behave like the DB: A is succeeded, unless excluded.
            return None if "pay-A" in where["id"]["not_in"] else flagged_a

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.payment.find_first = AsyncMock(side_effect=find_first)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=make_mock_order(status="paid"))
            mock_db.activitylog.find_many = AsyncMock(return_value=[flag_log])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        mock_db.activitylog.create.assert_not_awaited()
        alert.assert_not_awaited()

    async def test_a_capture_for_the_current_total_pays_the_order(self):
        """The everyday case with a real amount (Razorpay always sends one):
        captured == current total -> paid, paidAt set, no flag."""
        payment = MagicMock(id="pay-1", orderId="order-1", intentId="rzp_1", amount=141600, eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="rzp_1", event_id="evt_1", result="captured",
                                                   amount_paise=141600))
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._settle_late_capture", AsyncMock()) as late:
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=1)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(
                return_value=make_mock_order(status="pending_payment", total_amount_paise=141600)
            )

            await handle_webhook("fake", b"{}", Headers({}))

        late.assert_not_awaited()
        flip, paid_at = mock_db.order.update_many.await_args_list
        self.assertEqual(flip.kwargs["data"], {"status": "paid"})
        self.assertIn("paidAt", paid_at.kwargs["data"])

    async def test_a_payment_already_flagged_for_refund_never_pays_the_order(self):
        """Round 5 F2: the probe flagged A (old total). Staff set the price back to
        A's amount before A's webhook: A must still not pay the order."""
        payment_a = MagicMock(id="pay-A", orderId="order-1", intentId="rzp_A", amount=118000,
                              eventId=None, status="succeeded")
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="rzp_A", event_id="evt_A", result="captured",
                                                   amount_paise=118000))
        alert = AsyncMock()
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment_a)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=1)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(
                return_value=make_mock_order(status="pending_payment", total_amount_paise=118000)
            )
            mock_db.activitylog.find_many = AsyncMock(
                return_value=[SimpleNamespace(details={"paymentId": "pay-A", "reason": "late_capture_amount_mismatch"})]
            )
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        for call in mock_db.order.update_many.await_args_list:
            self.assertNotEqual(call.kwargs["data"].get("status"), "paid")
            self.assertNotIn("paidAt", call.kwargs["data"])
        mock_db.activitylog.create.assert_not_awaited()  # already flagged once
        alert.assert_not_awaited()

    async def test_new_quote_payment_pays_the_order_after_the_old_checkout_was_flagged(self):
        """F1's second half: A (118000, old checkout) was flagged; B pays the
        re-sent quote's 141600 -> the order is paid and B is not flagged."""
        payment_b = MagicMock(id="pay-B", orderId="order-1", intentId="rzp_B", amount=141600, eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="rzp_B", event_id="evt_B", result="captured",
                                                   amount_paise=141600))
        alert = AsyncMock()
        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment_b)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=1)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(
                return_value=make_mock_order(status="pending_payment", total_amount_paise=141600)
            )
            mock_db.activitylog.find_many = AsyncMock(
                return_value=[SimpleNamespace(details={"paymentId": "pay-A", "reason": "late_capture_amount_mismatch"})]
            )
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        self.assertEqual(mock_db.order.update_many.await_args_list[0].kwargs["data"], {"status": "paid"})
        mock_db.activitylog.create.assert_not_awaited()
        alert.assert_not_awaited()

    async def test_old_checkout_for_an_earlier_total_does_not_pay_a_pending_order(self):
        """#489, found in the third test round: decline -> re-quote (141600) ->
        accept -> new checkout B open (pending_payment). The old Razorpay
        checkout A (118000), still payable after the decline, is captured. A
        must not mark the order paid at the old amount (and B must not later
        look like a duplicate): it is flagged and the order stays payable."""
        payment_a = MagicMock(id="pay-A", orderId="order-1", intentId="rzp_A", amount=118000,
                              eventId=None, status="failed")
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="rzp_A", event_id="evt_A", result="captured",
                                                   amount_paise=118000))
        order = make_mock_order(status="pending_payment", total_amount_paise=141600)
        alert = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment_a)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=1)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(side_effect=[order, make_mock_order(status="pending_payment")])
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        mock_db.order.update_many.assert_not_awaited()  # not paid, no paidAt
        log_data = mock_db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["details"].data["reason"], "late_capture_amount_mismatch")
        self.assertEqual(log_data["details"].data["paymentId"], "pay-A")
        alert.assert_awaited_once()

    async def test_the_webhook_locks_the_order_before_the_payment_row(self):
        """Same lock order as a quote decline (order -> payments): no deadlock."""
        payment = MagicMock(id="payment-1", orderId="order-1", eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_o", result="captured"))
        events = []

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.order.update_many = AsyncMock(return_value=1)
            _in_one_tx(mock_db)
            mock_db.query_raw = AsyncMock(side_effect=lambda *a: events.append("lock order") or [])
            mock_db.payment.update = AsyncMock(side_effect=lambda **k: events.append("update payment"))

            await handle_webhook("fake", b"{}", Headers({}))

        self.assertEqual(events, ["lock order", "update payment"])

    async def test_late_capture_locks_the_order_before_reading_it(self):
        """Two captures for one order must decide one after the other."""
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_1", amount=150000, eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_l", result="captured",
                                                   amount_paise=150000))
        events = []

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", AsyncMock()):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.query_raw = AsyncMock(side_effect=lambda *a: events.append(("lock",) + a) or [])
            mock_db.order.find_unique = AsyncMock(
                side_effect=lambda **k: events.append(("read",)) or make_mock_order(status="cancelled")
            )
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        self.assertEqual(events[0][0], "lock")
        self.assertIn("FOR UPDATE", events[0][1])
        self.assertEqual(events[0][2], "order-1")
        self.assertEqual(events[1], ("read",))

    async def test_a_late_capture_that_cannot_mark_the_order_paid_is_flagged(self):
        """quote_approved read, but the move to paid matched nothing: never
        accept the money silently."""
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_1", amount=150000, eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_q", result="captured",
                                                   amount_paise=150000))
        alert = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=make_mock_order(status="quote_approved"))
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        log_data = mock_db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["details"].data["reason"], "late_capture_review_required")
        for call in mock_db.order.update_many.await_args_list:
            self.assertNotIn("paidAt", call.kwargs["data"])
        alert.assert_awaited_once()

    async def test_capture_on_a_refunded_order_is_flagged_not_dropped(self):
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_1", amount=150000, eventId=None)
        fake = FakeProvider(outcome=WebhookOutcome(intent_id="fake_1", event_id="evt_ref", result="captured",
                                                   amount_paise=150000))
        refunded = make_mock_order(status="refunded")
        alert = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=refunded)
            mock_db.activitylog.find_many = AsyncMock(return_value=[])
            mock_db.activitylog.create = AsyncMock()

            await handle_webhook("fake", b"{}", Headers({}))

        log_data = mock_db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["details"].data["reason"], "late_capture_review_required")
        mock_db.order.update_many.assert_not_awaited()
        alert.assert_awaited_once()


class TestVerifyNoCapturedPayment(unittest.IsolatedAsyncioTestCase):
    async def test_reconciles_and_blocks_decline_when_provider_reports_capture(self):
        fake = FakeProvider()
        fake.is_intent_captured = AsyncMock(return_value=True)
        pending = MagicMock(id="pay-1", orderId="order-1", gateway="fake", intentId="intent_1", status="pending",
                            amount=150000)

        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=make_mock_order())  # total 150000
        mock_db.payment.find_many = AsyncMock(return_value=[pending])
        mock_db.payment.update = AsyncMock()
        mock_db.order.update_many = AsyncMock(return_value=1)

        with patch("app.services.payments.service.get_provider", return_value=fake):
            with self.assertRaises(HTTPException) as ctx:
                await verify_no_captured_payment("order-1", db_client=mock_db)

        self.assertEqual(ctx.exception.status_code, 409)
        mock_db.payment.update.assert_awaited_once_with(where={"id": "pay-1"}, data={"status": "succeeded"})
        flip, paid_at = mock_db.order.update_many.await_args_list
        self.assertEqual(flip.kwargs, {
            "where": {"id": "order-1", "status": {"in": ["pending_payment", "quote_approved"]}},
            "data": {"status": "paid"},
        })
        self.assertEqual(paid_at.kwargs["where"], {"id": "order-1", "paidAt": None})
        self.assertIsNotNone(paid_at.kwargs["data"]["paidAt"].tzinfo)

    async def test_probe_capture_for_an_old_total_is_flagged_not_paid(self):
        """Round 4: a checkout opened at 118000, then staff repriced the order to
        133800 while it waited in pending_payment. The probe finds the old
        intent captured: it must not mark the order paid (underpaid, no
        alert); it flags it once and the order stays payable."""
        fake = FakeProvider()
        fake.is_intent_captured = AsyncMock(return_value=True)
        pending = MagicMock(id="pay-1", orderId="order-1", gateway="fake", intentId="intent_1", status="pending",
                            amount=118000)
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(
            return_value=make_mock_order(status="pending_payment", total_amount_paise=133800)
        )
        mock_db.payment.find_many = AsyncMock(return_value=[pending])
        mock_db.payment.update = AsyncMock()
        mock_db.order.update_many = AsyncMock(return_value=1)
        mock_db.activitylog.find_many = AsyncMock(return_value=[])
        mock_db.activitylog.create = AsyncMock()
        alert = AsyncMock()

        with patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert):
            await verify_no_captured_payment("order-1", db_client=mock_db)

        mock_db.payment.update.assert_awaited_once_with(where={"id": "pay-1"}, data={"status": "succeeded"})
        mock_db.order.update_many.assert_not_awaited()  # not paid, no paidAt
        log_data = mock_db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log_data["details"].data["reason"], "late_capture_amount_mismatch")
        self.assertEqual(log_data["details"].data["amountPaise"], 118000)
        self.assertEqual(log_data["details"].data["expectedOrderTotalPaise"], 133800)
        alert.assert_awaited_once()

    async def test_a_probe_flagged_capture_is_not_treated_as_an_open_checkout_on_pay(self):
        """Round 5: after the probe flags an old-total capture, Pay must not mark
        that captured row failed, nor 409 'complete the open session': it
        creates a checkout for the current total."""
        from datetime import datetime, timedelta, timezone
        for age in (timedelta(minutes=2), timedelta(minutes=30)):
            with self.subTest(age=age):
                order = make_mock_order(status="pending_payment", total_amount_paise=133800)
                old = MagicMock(id="pay-A", orderId="order-1", gateway="fake", intentId="intent_A",
                                status="pending", amount=118000, createdAt=datetime.now(timezone.utc) - age)
                fake = FakeProvider(intent=PaymentIntent(intent_id="intent_new", amount_paise=133800, currency="INR"))
                fake.is_intent_captured = AsyncMock(return_value=True)
                fake.close_intent = AsyncMock(return_value=False)
                with patch("app.services.payments.service.db") as mock_db, \
                     patch("app.services.payments.service.get_provider", return_value=fake), \
                     patch("app.services.payments.service._alert_staff_payment_issue", AsyncMock()):
                    mock_db.order.find_unique = AsyncMock(return_value=order)
                    mock_db.order.update_many = AsyncMock(return_value=1)
                    mock_db.payment.update_many = AsyncMock(return_value=0)
                    mock_db.payment.find_first = AsyncMock(return_value=None)
                    mock_db.payment.find_many = AsyncMock(return_value=[old])
                    mock_db.payment.update = AsyncMock()
                    mock_db.payment.create = AsyncMock(return_value=MagicMock(id="pay-new"))
                    mock_db.activitylog.find_many = AsyncMock(return_value=[])
                    mock_db.activitylog.create = AsyncMock()

                    result = await create_payment_intent("order-1")

                self.assertEqual(result["intentId"], "intent_new")
                updates = [c.kwargs["data"]["status"] for c in mock_db.payment.update.await_args_list]
                self.assertEqual(updates, ["succeeded"])  # never set back to failed
                fake.close_intent.assert_not_awaited()

    async def test_a_probe_flagged_capture_does_not_block_a_decline_as_an_open_checkout(self):
        from datetime import datetime, timezone
        fresh_captured = MagicMock(id="pay-A", orderId="order-1", gateway="fake", intentId="intent_A",
                                   status="pending", amount=118000, createdAt=datetime.now(timezone.utc))
        fake = FakeProvider()
        fake.is_intent_captured = AsyncMock(return_value=True)
        fake.close_intent = AsyncMock(return_value=False)
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(
            return_value=make_mock_order(status="pending_payment", total_amount_paise=133800)
        )
        mock_db.payment.find_many = AsyncMock(return_value=[fresh_captured])
        mock_db.payment.update = AsyncMock()
        mock_db.order.update_many = AsyncMock()
        mock_db.activitylog.find_many = AsyncMock(return_value=[])
        mock_db.activitylog.create = AsyncMock()

        with patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", AsyncMock()):
            await verify_no_captured_payment("order-1", db_client=mock_db, close_for_decline=True)

        fake.close_intent.assert_not_awaited()
        mock_db.order.update_many.assert_not_awaited()

    async def test_allows_decline_when_pending_intent_is_unpaid(self):
        fake = FakeProvider()
        fake.is_intent_captured = AsyncMock(return_value=False)
        pending = MagicMock(id="pay-1", orderId="order-1", gateway="fake", intentId="intent_1", status="pending", createdAt=None)

        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=make_mock_order())
        mock_db.payment.find_many = AsyncMock(return_value=[pending])

        with patch("app.services.payments.service.get_provider", return_value=fake):
            await verify_no_captured_payment("order-1", db_client=mock_db)

        # Caps query to newest pending rows so stale rows don't pile up calls.
        self.assertEqual(
            mock_db.payment.find_many.await_args.kwargs,
            {"where": {"orderId": "order-1", "status": "pending"}, "order": {"createdAt": "desc"}, "take": 2},
        )

    async def test_gateway_timeout_returns_clear_502(self):
        import asyncio
        fake = FakeProvider()

        async def slow_check(intent_id):
            await asyncio.sleep(0.2)
            return False

        fake.is_intent_captured = slow_check
        pending = MagicMock(id="pay-1", orderId="order-1", gateway="fake", intentId="intent_1", status="pending")
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=make_mock_order())
        mock_db.payment.find_many = AsyncMock(return_value=[pending])

        with patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._GATEWAY_CHECK_TIMEOUT_SECONDS", 0.01):
            with self.assertRaises(HTTPException) as ctx:
                await verify_no_captured_payment("order-1", db_client=mock_db)

        self.assertEqual(ctx.exception.status_code, 502)
        self.assertIn("timed out", ctx.exception.detail.lower())

    async def test_fresh_unclosable_intent_blocks_decline_with_clear_409(self):
        from datetime import datetime, timezone
        fake = FakeProvider()
        fake.is_intent_captured = AsyncMock(return_value=False)
        fake.close_intent = AsyncMock(return_value=False)
        fresh = MagicMock(
            id="pay-1", orderId="order-1", gateway="fake", intentId="intent_1", status="pending",
            createdAt=datetime.now(timezone.utc),
        )
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=make_mock_order())
        mock_db.payment.find_many = AsyncMock(return_value=[fresh])

        with patch("app.services.payments.service.get_provider", return_value=fake):
            with self.assertRaises(HTTPException) as ctx:
                await verify_no_captured_payment("order-1", db_client=mock_db, close_for_decline=True)

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("checkout session is still open", ctx.exception.detail.lower())
        self.assertIn("15 minutes", ctx.exception.detail)

    async def test_fresh_closable_intent_closes_and_allows_decline(self):
        from datetime import datetime, timezone
        fake = FakeProvider()
        fake.is_intent_captured = AsyncMock(return_value=False)
        fake.close_intent = AsyncMock(return_value=True)
        fresh = MagicMock(
            id="pay-1", orderId="order-1", gateway="fake", intentId="intent_1", status="pending",
            createdAt=datetime.now(timezone.utc),
        )
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=make_mock_order())
        mock_db.payment.find_many = AsyncMock(return_value=[fresh])

        with patch("app.services.payments.service.get_provider", return_value=fake):
            await verify_no_captured_payment("order-1", db_client=mock_db, close_for_decline=True)

        fake.close_intent.assert_awaited_once_with("intent_1")


    async def test_a_paid_order_blocks_decline_without_asking_the_gateway(self):
        from datetime import datetime, timezone
        order = make_mock_order(status="quote_approved")
        order.paidAt = datetime(2026, 12, 4, tzinfo=timezone.utc)
        fake = FakeProvider()
        fake.is_intent_captured = AsyncMock()
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.payment.find_many = AsyncMock()

        with patch("app.services.payments.service.get_provider", return_value=fake):
            with self.assertRaises(HTTPException) as ctx:
                await verify_no_captured_payment("order-1", db_client=mock_db)

        self.assertEqual(ctx.exception.status_code, 409)
        fake.is_intent_captured.assert_not_awaited()

    async def test_a_refund_flagged_capture_does_not_block_declining_the_current_quote(self):
        """#489: an old checkout captured after a re-quote is flagged for a refund
        and leaves paidAt unset. Its succeeded row must not block the decline
        (nor mark the order paid, as the old succeeded-row check did)."""
        flagged = MagicMock(id="pay-old", status="succeeded")
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=make_mock_order(status="placed"))
        mock_db.payment.find_first = AsyncMock(return_value=flagged)
        mock_db.payment.find_many = AsyncMock(return_value=[])
        mock_db.order.update_many = AsyncMock()

        await verify_no_captured_payment("order-1", db_client=mock_db, close_for_decline=True)

        mock_db.order.update_many.assert_not_awaited()


class TestValidStatusesUnlocked(unittest.TestCase):
    def test_payment_statuses_are_now_accepted(self):
        import inspect
        from app.api.routes import customer as customer_module

        source = inspect.getsource(customer_module.update_order_status)
        for s in ("pending_payment", "paid", "cancelled", "refunded"):
            self.assertIn(s, source)


class TestWebhookNotificationOutbox(unittest.IsolatedAsyncioTestCase):
    """#307 + #466: payment events publish inside handle_webhook's db.tx() only when
    the order is actually marked paid; flagged late captures never publish success."""

    async def test_flagged_late_capture_publishes_no_payment_succeeded_event(self):
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_1", amount=150000, eventId=None)
        outcome = WebhookOutcome(intent_id="fake_1", event_id="evt_late_flag", result="captured", amount_paise=150000)
        fake = FakeProvider(outcome=outcome)
        alert = AsyncMock()
        process_mock = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert), \
             patch("app.services.notifications.process_event", process_mock):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=0)
            mock_db.activitylog.create = AsyncMock()
            _in_one_tx(mock_db)
            mock_db.order.find_unique = AsyncMock(return_value=make_mock_order(status="cancelled"))

            await handle_webhook("fake", b"{}", Headers({}))

        mock_db.notificationevent.create.assert_not_awaited()
        process_mock.assert_not_awaited()
        alert.assert_awaited_once()

    async def test_publish_failure_inside_webhook_tx_rolls_back_transaction(self):
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_1", amount=150000, eventId=None)
        outcome = WebhookOutcome(intent_id="fake_1", event_id="evt_rb", result="captured", amount_paise=150000)
        fake = FakeProvider(outcome=outcome)
        alert = AsyncMock()
        process_mock = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert), \
             patch("app.services.notifications.process_event", process_mock):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update = AsyncMock()
            mock_db.order.update_many = AsyncMock(return_value=1)
            _in_one_tx(mock_db)
            mock_db.notificationevent.create = AsyncMock(side_effect=RuntimeError("outbox insert failed"))

            with self.assertRaises(RuntimeError):
                await handle_webhook("fake", b"{}", Headers({}))

            exc_type = mock_db.tx.return_value.__aexit__.await_args.args[0]
            self.assertIs(exc_type, RuntimeError)
        process_mock.assert_not_awaited()
        alert.assert_not_awaited()

    async def test_late_failed_webhook_on_succeeded_payment_publishes_no_event(self):
        """#551 + #466: late payment.failed matching no row (already succeeded) must not create a notificationevent."""
        payment = MagicMock(id="payment-1", orderId="order-1", intentId="fake_1", amount=150000, eventId=None)
        outcome = WebhookOutcome(intent_id="fake_1", event_id="evt_late_fail", result="failed", amount_paise=150000)
        fake = FakeProvider(outcome=outcome)
        alert = AsyncMock()
        process_mock = AsyncMock()

        with patch("app.services.payments.service.db") as mock_db, \
             patch("app.services.payments.service.get_provider", return_value=fake), \
             patch("app.services.payments.service._alert_staff_payment_issue", alert), \
             patch("app.services.notifications.process_event", process_mock):
            mock_db.payment.find_first = AsyncMock(return_value=payment)
            mock_db.payment.update_many = AsyncMock(return_value=0)
            mock_db.order.update_many = AsyncMock(return_value=0)
            mock_db.activitylog.create = AsyncMock()
            _in_one_tx(mock_db)

            await handle_webhook("fake", b"{}", Headers({}))

        mock_db.notificationevent.create.assert_not_awaited()
        process_mock.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
