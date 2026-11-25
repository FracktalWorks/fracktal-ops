"""
service.py — provider-neutral orchestration: which provider is active,
and what happens on intent creation / a verified webhook.

Nothing in this file knows anything gateway-specific -- that's the whole
point of the PaymentProvider split (base.py). Adding a third gateway
means one new class implementing PaymentProvider and one new line in
_PROVIDERS; this file does not change.
"""

import inspect
import os
import typing

from fastapi import HTTPException, status
from prisma import Json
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

    amount_paise = order.totalAmountPaise
    if not amount_paise:
        from app.services.money import to_paise
        amount_paise = to_paise(order.totalAmount)
    if not amount_paise or amount_paise <= 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Order has no valid total to charge.")

    if order.status == "quote_approved":
        await db.order.update_many(
            where={"id": order.id, "status": "quote_approved"},
            data={"status": "pending_payment"},
        )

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

    intent = await provider.create_intent(order_id=order.id, amount_paise=amount_paise, receipt=order.orderNumber)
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
        updated_count = await db.order.update_many(
            where={"id": payment.orderId, "status": "pending_payment"},
            data={"status": "paid"},
        )
        if isinstance(updated_count, int) and updated_count == 0:
            order = await db.order.find_unique(where={"id": payment.orderId})
            if order and getattr(order, "status", None) == "quote_approved":
                await db.order.update_many(
                    where={"id": payment.orderId, "status": "quote_approved"},
                    data={"status": "paid"},
                )
            elif order and getattr(order, "status", None) in ("placed", "cancelled"):
                # Late webhook race: a captured payment arrived after a
                # quote decline moved the order back to placed or cancelled.
                # Reconcile so a captured payment is never treated as unpaid.
                if order.status == "placed":
                    moved = await db.order.update_many(
                        where={"id": payment.orderId, "status": "placed"},
                        data={"status": "paid"},
                    )
                    if moved:
                        await db.quotelineitem.update_many(
                            where={"orderId": payment.orderId, "status": "rejected", "sentAt": {"not": None}},
                            data=typing.cast(typing.Any, {"status": "accepted"}),
                        )
                await db.activitylog.create(
                    data=typing.cast(
                        typing.Any,
                        {
                            "orderId": payment.orderId,
                            "action": "late_payment_captured_after_decline",
                            "details": Json({
                                "paymentId": payment.id,
                                "intentId": getattr(payment, "intentId", None),
                                "gateway": provider.name,
                                "previousOrderStatus": str(order.status),
                            }),
                        },
                    )
                )


async def verify_no_captured_payment(order_id: str, *, db_client: typing.Any = None) -> None:
    """Confirm neither local DB nor the payment gateway shows a captured
    payment for `order_id` before allowing a quote decline. If a pending
    gateway intent actually settled (webhook delayed/in-flight), reconcile
    the order to `paid` and reject the decline with 409 Conflict."""
    client = db_client or db
    payment_repo = getattr(client, "payment", None)
    if not payment_repo or not hasattr(payment_repo, "find_many"):
        return

    res = payment_repo.find_many(where={"orderId": order_id})
    if not inspect.isawaitable(res):
        return
    payments = await res or []

    async def _mark_order_paid() -> None:
        order_repo = getattr(client, "order", None)
        if order_repo and hasattr(order_repo, "update_many"):
            upd = order_repo.update_many(
                where={"id": order_id, "status": {"in": ["pending_payment", "quote_approved"]}},
                data={"status": "paid"},
            )
            if inspect.isawaitable(upd):
                await upd

    for p in payments:
        if getattr(p, "status", None) == "succeeded":
            await _mark_order_paid()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Cannot decline quote: payment has already been completed for this order.",
            )

    for p in payments:
        if getattr(p, "status", None) != "pending":
            continue
        provider = get_provider(getattr(p, "gateway", None))
        if await provider.is_intent_captured(p.intentId):
            upd_pay = payment_repo.update(where={"id": p.id}, data={"status": "succeeded"})
            if inspect.isawaitable(upd_pay):
                await upd_pay
            await _mark_order_paid()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Cannot decline quote: payment has already been captured for this order.",
            )
