"""
payments.py — Razorpay integration (test-mode only for now).

Same key pair shape ships to production later -- swapping RAZORPAY_KEY_ID/
RAZORPAY_KEY_SECRET/RAZORPAY_WEBHOOK_SECRET from test to live values is the
only change needed, per docs/contracts/orders.md §5's already-documented
target design (POST .../payment-intent, POST /api/webhooks/payment).

Deliberately out of scope here (see TEAM-TASKS.md): real GST/place-of-supply
tax logic, invoice PDF generation, "pay later" admin-flag gating, and the
KYC-gated live-mode flow.
"""

import os
import typing

import razorpay
from fastapi import HTTPException, status
from starlette.concurrency import run_in_threadpool

from app.api.core.db import db

_GATEWAY_METHODS = {"card", "upi"}


def is_gateway_method(payment_method_enum: str) -> bool:
    """True for payment methods that go through Razorpay rather than
    the existing bank_transfer/pay_later manual-confirmation flow."""
    return payment_method_enum in _GATEWAY_METHODS


def _client() -> razorpay.Client:
    key_id = os.environ.get("RAZORPAY_KEY_ID")
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Payment gateway is not configured (RAZORPAY_KEY_ID/RAZORPAY_KEY_SECRET unset).",
        )
    return razorpay.Client(auth=(key_id, key_secret))


async def create_payment_intent(order_id: str) -> dict:
    """
    Creates a Razorpay Order (their term for a payment intent -- not to be
    confused with our own Order model) for the given Order's total, and
    persists a pending Payment row. Returns the shape the frontend needs
    to open Razorpay's Checkout.js widget.
    """
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")

    amount_paise = order.totalAmountPaise
    if not amount_paise:
        from app.services.money import to_paise
        amount_paise = to_paise(order.totalAmount)
    if not amount_paise or amount_paise <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Order has no valid total to charge.")

    client = _client()
    try:
        # razorpay-python is a synchronous SDK (requests under the hood) --
        # calling it directly with no await/offload from this async route
        # handler blocks the whole event loop for the full Razorpay API
        # round trip, stalling every other in-flight request whenever
        # Razorpay is slow or unreachable.
        razorpay_order = await run_in_threadpool(
            client.order.create,
            {
                "amount": amount_paise,
                "currency": "INR",
                "receipt": order.orderNumber,
                "payment_capture": 1,
            },
        )
    except Exception as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Payment gateway error: {e}")

    await db.payment.create(
        data=typing.cast(
            typing.Any,
            {
                "orderId": order.id,
                "gateway": "razorpay",
                "intentId": razorpay_order["id"],
                "amount": amount_paise,
                "status": "pending",
            },
        )
    )

    return {
        "intentId": razorpay_order["id"],
        "amount": amount_paise,
        "currency": "INR",
        "keyId": os.environ.get("RAZORPAY_KEY_ID"),
        "orderId": order.id,
        "orderNumber": order.orderNumber,
    }


async def handle_webhook(raw_body: bytes, signature: str) -> None:
    """
    Verifies the webhook signature, dedupes on the event's own id, and
    idempotently transitions the Order to "paid" on payment.captured.
    A replayed webhook is a safe no-op, never a double-credit.
    """
    webhook_secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET")
    if not webhook_secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Webhook secret not configured.")

    client = razorpay.Client(auth=("", ""))
    try:
        # Synchronous SDK call (HMAC verification, no network I/O) --
        # still offloaded for consistency with the rest of this module and
        # to keep this webhook handler's event-loop behavior uniform, even
        # though this specific call is CPU-only and fast.
        await run_in_threadpool(
            client.utility.verify_webhook_signature, raw_body.decode("utf-8"), signature, webhook_secret
        )
    except razorpay.errors.SignatureVerificationError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid webhook signature.")

    import json
    event = json.loads(raw_body)
    event_id = event.get("id")
    event_type = event.get("event")

    # payment.failed previously fell through this check silently -- the
    # Payment row stayed "pending" forever with no record a failure ever
    # happened, and the Order stayed at "pending_payment" indefinitely with
    # no way for staff to even see that state (the internal status dropdown
    # didn't offer it as an option either -- see InternalOrderDetail.tsx's
    # DROPDOWN_STATUSES, fixed the same day). Deliberately conservative:
    # marks the Payment row failed for a real audit trail, but does NOT
    # touch Order.status -- a failed attempt doesn't mean the customer won't
    # retry, and the actual order disposition (retry vs. cancel) is a staff
    # call, not this webhook's to make. Found live 2026-08-19.
    if event_type not in ("payment.captured", "payment.failed"):
        return

    payload = event.get("payload", {}).get("payment", {}).get("entity", {})
    razorpay_order_id = payload.get("order_id")
    if not razorpay_order_id:
        return

    payment = await db.payment.find_first(where={"intentId": razorpay_order_id, "gateway": "razorpay"})
    if not payment:
        return

    # Exact replay of an already-processed event for this payment -- no-op.
    if event_id and payment.eventId == event_id:
        return

    new_status = "succeeded" if event_type == "payment.captured" else "failed"
    try:
        await db.payment.update(where={"id": payment.id}, data={"status": new_status, "eventId": event_id})
    except Exception as e:
        if "Unique constraint" in str(e):
            # Eventid is globally unique -- a truly concurrent redelivery
            # of this same event already claimed it on another request.
            # Already being handled, safe to stop here.
            return
        raise

    if event_type == "payment.captured":
        # where-guarded update is naturally idempotent: a replay/duplicate
        # finds the Order already "paid", matches zero rows, and no-ops.
        await db.order.update_many(
            where={"id": payment.orderId, "status": "pending_payment"},
            data={"status": "paid"},
        )
