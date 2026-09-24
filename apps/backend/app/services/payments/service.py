"""
service.py — provider-neutral orchestration: which provider is active,
and what happens on intent creation / a verified webhook.

Nothing in this file knows anything gateway-specific -- that's the whole
point of the PaymentProvider split (base.py). Adding a third gateway
means one new class implementing PaymentProvider and one new line in
_PROVIDERS; this file does not change.
"""

import os
import typing

from fastapi import HTTPException, status
from starlette.datastructures import Headers

from app.api.core.db import db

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
    client_config the active provider's widget/redirect flow needs."""
    order = await db.order.find_unique(where={"id": order_id})
    if not order:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Order '{order_id}' not found.")

    amount_paise = order.totalAmountPaise
    if not amount_paise:
        from app.services.money import to_paise
        amount_paise = to_paise(order.totalAmount)
    if not amount_paise or amount_paise <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Order has no valid total to charge.")

    provider = get_provider()

    existing_payment = await db.payment.find_first(
        where={
            "orderId": order.id,
            "status": "pending",
        }
    )

    if existing_payment:
        intent = await provider.reuse_intent(
            intent_id=existing_payment.intentId,
            order_id=order.id,
            amount_paise=amount_paise,
            receipt=order.orderNumber,
        )

        # If provider generated a new gateway intent (e.g. PineLabs missing redirect URL),
        # update the existing row to track the new intent instead of creating a duplicate.
        if intent.intent_id != existing_payment.intentId:
            await db.payment.update(
                where={"id": existing_payment.id},
                data={"intentId": intent.intent_id, "gateway": provider.name}
            )
    else:
        intent = await provider.create_intent(order_id=order.id, amount_paise=amount_paise, receipt=order.orderNumber)

        await db.payment.create(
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

        # Race-safety guard: handle concurrent requests creating duplicate pending rows
        pending_payments = await db.payment.find_many(
            where={"orderId": order.id, "status": "pending"},
            order={"createdAt": "asc"}
        )
        if len(pending_payments) > 1:
            winner = pending_payments[0]
            if winner.intentId != intent.intent_id:
                # We lost the race. Clean up the duplicate intent we just created in the DB
                # and return the winner instead.
                await db.payment.delete_many(where={"intentId": intent.intent_id})
                intent = await provider.reuse_intent(
                    intent_id=winner.intentId,
                    order_id=order.id,
                    amount_paise=amount_paise,
                    receipt=order.orderNumber,
                )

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
    try:
        await db.payment.update(where={"id": payment.id}, data={"status": new_status, "eventId": outcome.event_id})
    except Exception as e:
        if "Unique constraint" in str(e):
            # eventId is globally unique -- a truly concurrent redelivery
            # of this same event already claimed it on another request.
            # Already being handled, safe to stop here.
            return
        raise

    if outcome.result == "captured":
        # where-guarded update is naturally idempotent: a replay/duplicate
        # finds the Order already "paid", matches zero rows, and no-ops.
        # A failed outcome deliberately never touches Order.status -- a
        # failed attempt doesn't mean the customer won't retry, and the
        # actual disposition (retry vs. cancel) is a staff call, not this
        # webhook's to make.
        await db.order.update_many(
            where={"id": payment.orderId, "status": "pending_payment"},
            data={"status": "paid"},
        )
