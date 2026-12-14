"""
razorpay_provider.py — RazorpayProvider(PaymentProvider).

Pure refactor of the pre-2026-09-08 app/services/payments.py -- same
Razorpay SDK calls, same threadpool-offload reasoning (razorpay-python is
synchronous/requests-based; calling it directly from an async route would
block the whole event loop for the full round trip), same webhook
verification/dedupe contract. Behavior is unchanged; only the shape
around it (implementing PaymentProvider instead of being the only
provider that exists) is new. This is the actual production plan --
Pine Labs (pinelabs_provider.py) is test-mode only, per Pavan 2026-09-08.
"""

import json
import logging
import os
from typing import Mapping, Optional

import razorpay
from fastapi import HTTPException, status
from starlette.concurrency import run_in_threadpool

from .base import PaymentIntent, PaymentProvider, WebhookOutcome
from app.api.core.errors import server_error

logger = logging.getLogger("uvicorn")


class RazorpayProvider(PaymentProvider):
    name = "razorpay"

    def __init__(self) -> None:
        key_id = os.environ.get("RAZORPAY_KEY_ID")
        key_secret = os.environ.get("RAZORPAY_KEY_SECRET")
        if not key_id or not key_secret:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Payment gateway is not configured (RAZORPAY_KEY_ID/RAZORPAY_KEY_SECRET unset).",
            )
        self._key_id = key_id
        self._client = razorpay.Client(auth=(key_id, key_secret))

    async def create_intent(self, *, order_id: str, amount_paise: int, receipt: str) -> PaymentIntent:
        try:
            razorpay_order = await run_in_threadpool(
                self._client.order.create,
                {
                    "amount": amount_paise,
                    "currency": "INR",
                    "receipt": receipt,
                    "payment_capture": 1,
                },
            )
        except Exception:
            raise server_error(502, "Payment gateway error")

        return PaymentIntent(
            intent_id=razorpay_order["id"],
            amount_paise=amount_paise,
            currency="INR",
            client_config={"keyId": self._key_id},
        )

    async def reuse_intent(self, intent_id: str, *, amount_paise: int) -> Optional[PaymentIntent]:
        # A Razorpay order accepts repeated checkout attempts until one is
        # paid, and the widget config is static (keyId), so reuse is free.
        return PaymentIntent(
            intent_id=intent_id,
            amount_paise=amount_paise,
            currency="INR",
            client_config={"keyId": self._key_id},
        )

    async def is_intent_captured(self, intent_id: str) -> bool:
        try:
            payments_resp = await run_in_threadpool(self._client.order.payments, intent_id)
            items = (payments_resp or {}).get("items") or []
            if any((p or {}).get("status") == "captured" for p in items):
                return True
            order_resp = await run_in_threadpool(self._client.order.fetch, intent_id)
            return (order_resp or {}).get("status") == "paid"
        except Exception:
            raise server_error(502, "Unable to verify payment status with payment gateway")

    async def close_intent(self, intent_id: str) -> bool:
        # Razorpay Orders API has no endpoint to cancel or expire an unpaid order
        # (only `notes` can be edited on an order). Unpaid orders remain payable
        # until paid, so callers must guard fresh intents on our side.
        return False

    async def refund_payment(
        self,
        *,
        intent_id: str,
        amount_paise: int,
        gateway_payment_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> Optional[str]:
        try:
            payment_id = gateway_payment_id
            if not payment_id:
                payments_resp = await run_in_threadpool(self._client.order.payments, intent_id)
                items = (payments_resp or {}).get("items") or []
                captured = next((p for p in items if (p or {}).get("status") == "captured"), None)
                payment_id = (captured or {}).get("id")
            if not payment_id:
                return None
            refund_resp = await run_in_threadpool(
                self._client.payment.refund,
                payment_id,
                {"amount": amount_paise, "notes": {"reason": reason or "late_payment_after_cancel"}},
            )
            return (refund_resp or {}).get("id") or "submitted"
        except Exception as exc:
            logger.warning(f"Razorpay refund failed for intent {intent_id}: {exc}")
            return None

    async def parse_webhook(self, raw_body: bytes, headers: Mapping[str, str]) -> WebhookOutcome:
        webhook_secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET")
        if not webhook_secret:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Webhook secret not configured.")

        signature = headers.get("x-razorpay-signature", "")
        try:
            # Synchronous SDK call (HMAC verification, no network I/O) --
            # still offloaded for consistency with create_intent and to
            # keep this handler's event-loop behavior uniform, even
            # though this specific call is CPU-only and fast.
            await run_in_threadpool(
                self._client.utility.verify_webhook_signature,
                raw_body.decode("utf-8"),
                signature,
                webhook_secret,
            )
        except razorpay.errors.SignatureVerificationError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid webhook signature.")

        event = json.loads(raw_body)
        event_id = event.get("id")
        event_type = event.get("event")

        # payment.failed is handled (not silently dropped) -- see
        # service.py's handle_webhook for why a failed attempt only marks
        # the Payment row, never Order.status.
        if event_type not in ("payment.captured", "payment.failed"):
            return WebhookOutcome(intent_id="", event_id=event_id, result="ignored")

        payload = event.get("payload", {}).get("payment", {}).get("entity", {})
        razorpay_order_id = payload.get("order_id")
        if not razorpay_order_id:
            return WebhookOutcome(intent_id="", event_id=event_id, result="ignored")

        raw_amount = payload.get("amount")
        amount_paise = raw_amount if isinstance(raw_amount, int) else None
        result = "captured" if event_type == "payment.captured" else "failed"
        return WebhookOutcome(
            intent_id=razorpay_order_id,
            event_id=event_id,
            result=result,
            amount_paise=amount_paise,
            gateway_payment_id=payload.get("id"),
        )
