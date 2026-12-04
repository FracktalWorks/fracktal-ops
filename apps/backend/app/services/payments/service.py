"""
service.py — provider-neutral orchestration: which provider is active,
and what happens on intent creation / a verified webhook.

Nothing in this file knows anything gateway-specific -- that's the whole
point of the PaymentProvider split (base.py). Adding a third gateway
means one new class implementing PaymentProvider and one new line in
_PROVIDERS; this file does not change.
"""

import logging
import os
import typing
from datetime import datetime, timezone

from fastapi import HTTPException, status
from prisma.errors import UniqueViolationError
from starlette.datastructures import Headers

from app.api.core.db import db

logger = logging.getLogger("uvicorn")

from .base import PaymentProvider
from .pinelabs_provider import PineLabsProvider
from .razorpay_provider import RazorpayProvider

_GATEWAY_METHODS = {"card", "upi"}

#: Registry of every known provider by its `Payment.gateway` value.
#: Constructing is cheap (env var reads only) -- see base.py's docstring
#: on why a fresh instance per call is fine, not a missed-caching bug.
_PROVIDERS: dict[str, type[PaymentProvider]] = {
    "razorpay": RazorpayProvider,
    "pinelabs": PineLabsProvider,
}


def is_gateway_method(payment_method_enum: str) -> bool:
    """True for payment methods that go through a gateway provider rather
    than the existing bank_transfer/pay_later manual-confirmation flow.
    Independent of which provider is active -- this is about the
    customer's chosen payment *method*, not the gateway behind it."""
    return payment_method_enum in _GATEWAY_METHODS


def get_provider(name: typing.Optional[str] = None) -> PaymentProvider:
    """Resolve a provider by name, defaulting to PAYMENT_PROVIDER (itself
    defaulting to "razorpay", the actual production plan). Used directly
    with an explicit name by the webhook route (the URL names the
    provider, e.g. /api/webhooks/payment/pinelabs) and with no argument
    by create_payment_intent (uses whichever provider is currently
    configured as active)."""
    resolved = name or os.environ.get("PAYMENT_PROVIDER", "razorpay")
    provider_cls = _PROVIDERS.get(resolved)
    if not provider_cls:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown payment provider '{resolved}'.")
    return provider_cls()


async def create_payment_intent(order_id: str) -> dict:
    """Creates a payment intent via the currently-active provider for the
    given Order's total, and persists a pending Payment row. Returns the
    shape the frontend needs, merging in whatever provider-specific
    client_config the active provider's widget/redirect flow needs.
    Rejects orders that are not in pending_payment status or are already paid.
    Reuses existing pending payment intents to avoid duplicate gateway orders."""
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")

    # An order whose staff quote the customer accepted (review before
    # payment) is payable: it becomes pending_payment as they start paying,
    # so the webhook's pending_payment -> paid applies. Without this, Pay on
    # an accepted quote was a 409 and no reviewed order could be paid online
    # (found in the 2026-10-16 flow review).
    if order.status not in ("pending_payment", "quote_approved"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Order '{order_id}' is no longer pending payment."
        )

    succeeded_payment = await db.payment.find_first(where={"orderId": order.id, "status": "succeeded"})
    if succeeded_payment:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Order '{order_id}' has already been paid."
        )

    from app.services.money import paise_of
    amount_paise = paise_of(order, "totalAmount")
    if not amount_paise or amount_paise <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Order has no valid total to charge.")

    claimed_from_quote_approved = False
    if order.status == "quote_approved":
        claimed = await db.order.update_many(
            where={"id": order.id, "status": "quote_approved"},
            data={"status": "pending_payment"},
        )
        if not claimed:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Order '{order_id}' is no longer eligible for payment (quote may have been recalled).",
            )
        claimed_from_quote_approved = True

    provider = get_provider()

    # #208: a retried checkout (double click, back button, page reload)
    # reuses the order's open intent instead of piling up pending rows.
    # Only an intent from the same gateway for the same amount qualifies:
    # a Razorpay order is locked to the amount it was created with, and a
    # PAYMENT_PROVIDER switch must not hand one gateway's id to another.
    reusable = {"orderId": order.id, "status": "pending", "gateway": provider.name, "amount": amount_paise}
    existing = await db.payment.find_first(where=reusable, order={"createdAt": "asc"})
    if existing:
        intent = await provider.reuse_intent(existing.intentId, amount_paise=amount_paise)
        if intent:
            return _intent_response(order, intent)

    async def _release_claim():
        # Nothing was charged and no payment row exists: hand the order back
        # to quote_approved so the customer can try again.
        if claimed_from_quote_approved:
            await db.order.update_many(
                where={"id": order.id, "status": "pending_payment"},
                data={"status": "quote_approved"},
            )

    try:
        intent = await provider.create_intent(order_id=order.id, amount_paise=amount_paise, receipt=order.orderNumber)
    except Exception:
        await _release_claim()
        raise
    try:
        created = await db.payment.create(
            data=typing.cast(
                typing.Any,
                {
                    "orderId": order.id,
                    "gateway": provider.name,
                    "intentId": intent.intent_id,
                    "amount": intent.amount_paise,
                    "status": "pending",
                },
            )
        )
    except UniqueViolationError:
        # payments is unique on (gateway, intentId) (#449 M5). A gateway that
        # hands back the same order id for a repeat request (Pine Labs keys on
        # our order number) means the row is already here: use it. The same
        # id on another order would be a gateway fault, never silently shared.
        same = await db.payment.find_first(where={"gateway": provider.name, "intentId": intent.intent_id})
        if same and same.orderId == order.id:
            return _intent_response(order, intent)
        await _release_claim()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The payment gateway returned a payment id already in use. Try again.")

    # Two concurrent requests can both miss the lookup above and each
    # create a row. Both then see the same oldest row here; the later one
    # drops its own row and returns the oldest, so the customer only ever
    # holds one open intent. (Its unused gateway order simply expires.)
    oldest = await db.payment.find_first(where=reusable, order={"createdAt": "asc"})
    if oldest and oldest.id != created.id:
        reused = await provider.reuse_intent(oldest.intentId, amount_paise=amount_paise)
        if reused:
            await db.payment.delete(where={"id": created.id})
            intent = reused

    return _intent_response(order, intent)


def _intent_response(order, intent) -> dict:
    return {
        "intentId": intent.intent_id,
        "amount": intent.amount_paise,
        "currency": intent.currency,
        "orderId": order.id,
        "orderNumber": order.orderNumber,
        **intent.client_config,
    }


async def handle_webhook(provider_name: str, raw_body: bytes, headers: Headers) -> None:
    """Resolves the named provider, verifies+parses the webhook through
    it, then applies the same gateway-neutral outcome handling regardless
    of which gateway sent it: dedupe on the event's own id, and
    idempotently transition the Order to "paid" on a captured outcome. A
    replayed webhook is a safe no-op, never a double-credit."""
    provider = get_provider(provider_name)
    outcome = await provider.parse_webhook(raw_body, headers)

    if outcome.result == "ignored":
        return

    payment = await db.payment.find_first(where={"intentId": outcome.intent_id, "gateway": provider.name})
    if not payment:
        return

    # Exact replay of an already-processed event for this payment -- no-op.
    if outcome.event_id and payment.eventId == outcome.event_id:
        return

    new_status = "succeeded" if outcome.result == "captured" else "failed"
    # One transaction: a payment marked succeeded always has its order's
    # paidAt. Apart, a failure in between left the event claimed (a redelivery
    # stops at the eventId check above) and the order never marked paid.
    try:
        async with db.tx() as tx:
            await tx.payment.update(where={"id": payment.id}, data={"status": new_status, "eventId": outcome.event_id})
            if outcome.result == "captured":
                # where-guarded updates are naturally idempotent: a replay
                # finds paidAt set / the Order already "paid" and no-ops.
                # paidAt is written whatever the status is by now; the status
                # moves only from pending_payment. A failed outcome
                # deliberately never touches the Order -- a failed attempt
                # doesn't mean the customer won't retry, and the actual
                # disposition (retry vs. cancel) is a staff call, not this
                # webhook's to make.
                await tx.order.update_many(
                    where={"id": payment.orderId, "paidAt": None},
                    data=typing.cast(typing.Any, {"paidAt": datetime.now(timezone.utc)}),
                )
                await tx.order.update_many(
                    where={"id": payment.orderId, "status": "pending_payment"},
                    data={"status": "paid"},
                )
    except Exception as e:
        if "Unique constraint" in str(e):
            # eventId is globally unique -- a truly concurrent redelivery
            # of this same event already claimed it on another request.
            # Already being handled, safe to stop here.
            return
        raise
    try:
        from app.services.notifications import (
            EVENT_PAYMENT_FAILED,
            EVENT_PAYMENT_SUCCEEDED,
            publish_payment_event,
        )

        event_type = EVENT_PAYMENT_SUCCEEDED if outcome.result == "captured" else EVENT_PAYMENT_FAILED
        order = None
        if hasattr(db, "order") and hasattr(db.order, "find_unique"):
            try:
                order_res = db.order.find_unique(where={"id": payment.orderId})
                if typing.iscoroutine(order_res) or hasattr(order_res, "__await__"):
                    order = await order_res
                else:
                    order = order_res
            except Exception:
                order = None

        payload = {
            "paymentId": payment.id,
            "orderId": payment.orderId,
            "orderNumber": getattr(order, "orderNumber", None) if order else None,
            "amount": (payment.amount or 0) / 100,
            "gateway": provider.name,
            "reason": getattr(outcome, "reason", None) or ("Payment captured successfully" if outcome.result == "captured" else "Payment capture failed"),
        }
        pay_evt = await publish_payment_event(
            payment_id=payment.id,
            event_type=event_type,
            provider_event_id=outcome.event_id,
            payload=payload,
        )
        if pay_evt:
            from app.services.notifications import process_event
            await process_event(pay_evt.id)
    except Exception as notif_err:
        logger.warning(f"Failed to process payment notification event for payment {payment.id}: {notif_err}")
