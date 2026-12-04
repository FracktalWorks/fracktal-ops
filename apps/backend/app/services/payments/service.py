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
from prisma import Json
from prisma.errors import UniqueViolationError
from starlette.datastructures import Headers

from app.api.core.db import db

from .base import PaymentProvider
from .pinelabs_provider import PineLabsProvider
from .razorpay_provider import RazorpayProvider

logger = logging.getLogger(__name__)

# Statuses an order reaches only once it has been paid.
_POST_PAYMENT_STATUSES = {"paid", "confirmed", "in_production", "quality_check", "ready", "shipped", "delivered"}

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
    # A checkout abandoned longer than the TTL is closed first (#481), so
    # neither this lookup nor the one after creating a row hands it back.
    from app.services.production_gate import expire_stale_pending_payments
    await expire_stale_pending_payments(order.id, client=db)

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
    held_id = created.id
    if oldest and oldest.id != created.id:
        reused = await provider.reuse_intent(oldest.intentId, amount_paise=amount_paise)
        if reused:
            await db.payment.delete(where={"id": created.id})
            intent = reused
            held_id = oldest.id

    # Staff may have recalled the quote while this checkout was starting
    # (#481). Recall refuses while a live pending payment exists, so check
    # the order once more now that ours does: if it moved, close ours.
    current = await db.order.find_unique(where={"id": order.id})
    if not current or str(current.status) != "pending_payment":
        await db.payment.update_many(where={"id": held_id, "status": "pending"}, data={"status": "failed"})
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This order changed while checkout was starting (the quote may have been recalled). Refresh the page.",
        )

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
    moved = 0
    try:
        async with db.tx() as tx:
            await tx.payment.update(where={"id": payment.id}, data={"status": new_status, "eventId": outcome.event_id})
            if outcome.result == "captured":
                # where-guarded update is naturally idempotent: a replay
                # finds the Order already "paid" and no-ops. Only an order in
                # pending_payment moves to paid + gets paidAt; a late capture
                # after recall/decline leaves the order untouched and is flagged
                # for staff reconciliation below.
                moved = await tx.order.update_many(
                    where={"id": payment.orderId, "status": "pending_payment"},
                    data=typing.cast(typing.Any, {"status": "paid", "paidAt": datetime.now(timezone.utc)}),
                )
    except Exception as e:
        if "Unique constraint" in str(e):
            # eventId is globally unique -- a truly concurrent redelivery
            # of this same event already claimed it on another request.
            # Already being handled, safe to stop here.
            return
        raise

    if outcome.result == "captured" and not moved:
        await _flag_payment_for_staff(payment, provider.name)


RECONCILIATION_ACTION = "payment_reconciliation_required"


async def _flag_payment_for_staff(payment: typing.Any, provider_name: str) -> None:
    """Money arrived that the order can't take: it was recalled, cancelled
    or declined while checkout was open, or it is a second payment on an
    order that is already paid. The Payment row stays 'succeeded'; this adds
    one activity-log entry per payment, which the staff order page shows as
    a banner, so someone checks it and refunds in the gateway if needed."""
    from app.services.production_gate import is_paid

    order = await db.order.find_unique(where={"id": payment.orderId})
    if not order:
        return
    order_status = str(getattr(order, "status", "") or "")
    other_paid = await db.payment.find_first(
        where={"orderId": order.id, "status": "succeeded", "id": {"not": payment.id}}
    )
    if (is_paid(order) or order_status in _POST_PAYMENT_STATUSES) and not other_paid:
        return  # this capture is the order's own payment; nothing to reconcile

    for log in await db.activitylog.find_many(where={"orderId": order.id, "action": RECONCILIATION_ACTION}):
        details = getattr(log, "details", None)
        if isinstance(details, dict) and details.get("paymentId") == payment.id:
            return  # already flagged (a second webhook for the same payment)

    reason = "second_payment" if other_paid else "order_not_awaiting_payment"
    logger.warning(
        "Payment needs staff reconciliation: order=%s payment=%s status=%s reason=%s",
        order.id, payment.id, order_status, reason,
    )
    await db.activitylog.create(
        data=typing.cast(typing.Any, {
            "orderId": order.id,
            "action": RECONCILIATION_ACTION,
            "details": Json({
                "paymentId": payment.id,
                "gateway": getattr(payment, "gateway", None) or provider_name,
                "intentId": getattr(payment, "intentId", None),
                "amountPaise": getattr(payment, "amount", None),
                "orderStatus": order_status,
                "reason": reason,
            }),
        })
    )
