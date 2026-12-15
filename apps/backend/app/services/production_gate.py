"""May an order go to production (the factory floor) yet?

One rule for both POST .../send-to-production and the order page, which used
to offer Send to Production for an approved-but-unpaid order and then show a
browser alert when the server refused it (found 2026-10-23, FW-1A16767E387).

- A review-before-payment order goes only once it is paid.
- A card/UPI order goes only once the gateway has confirmed the payment.
- A bank_transfer / pay_later order that skipped review goes once staff
  record its payment (POST .../payments/manual), or when staff send it
  anyway with a written reason, which is logged (#479, owner decision
  2026-12-12; until then these were not blocked, per 2026-09-09).

"Paid" means `orders.paidAt`, written with the succeeded Payment row (the
gateway webhook and a recorded payment both write one), not the order's
status. The status says "paid" only until the order moves on: FW-1A16767E387,
paid and sent, then read "Waiting for payment" at In Production (2026-10-26),
and a paid order moved to Confirmed from the status menu could never be sent.
"""

import math
import os
import typing
from datetime import datetime, timedelta, timezone

from app.api.core.db import db
from app.services.payments import is_gateway_method

# A checkout the customer abandoned stops counting as "in flight" after this
# long, so staff can recall the quote instead of the order being stuck in
# pending_payment forever (#481). A late payment on it is still recorded
# (handle_webhook flags it for staff). Env, not an EngineSetting: it's an
# operational timeout, not a price.
#
# Relationship with PAYMENT_INTENT_DECLINE_LOCK_SECONDS (default 900s = 15m):
# Because Razorpay intents cannot be closed remotely, decline is locked for
# PAYMENT_INTENT_DECLINE_LOCK_SECONDS; PENDING_PAYMENT_TTL_MINUTES must be
# strictly longer than that lock (at least ceil(lock_seconds / 60) + 1 minutes)
# so recall never treats an unclosable, still-active checkout as abandoned
# before the customer's decline lock has elapsed.
PAYMENT_INTENT_DECLINE_LOCK_SECONDS = int(os.environ.get("PAYMENT_INTENT_DECLINE_LOCK_SECONDS", "900"))
PENDING_PAYMENT_TTL_MINUTES = int(os.environ.get("PENDING_PAYMENT_TTL_MINUTES", "30"))
_MIN_PENDING_TTL_MINUTES = math.ceil(max(0, PAYMENT_INTENT_DECLINE_LOCK_SECONDS) / 60) + 1
if PAYMENT_INTENT_DECLINE_LOCK_SECONDS < 0:
    raise ValueError(
        f"PAYMENT_INTENT_DECLINE_LOCK_SECONDS must be non-negative (got {PAYMENT_INTENT_DECLINE_LOCK_SECONDS})."
    )
if PENDING_PAYMENT_TTL_MINUTES < _MIN_PENDING_TTL_MINUTES:
    raise ValueError(
        f"PENDING_PAYMENT_TTL_MINUTES ({PENDING_PAYMENT_TTL_MINUTES}) must be at least "
        f"{_MIN_PENDING_TTL_MINUTES} (ceil(PAYMENT_INTENT_DECLINE_LOCK_SECONDS / 60) + 1 for "
        f"PAYMENT_INTENT_DECLINE_LOCK_SECONDS={PAYMENT_INTENT_DECLINE_LOCK_SECONDS})."
    )


def _stale_before(now: typing.Optional[datetime] = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current - timedelta(minutes=PENDING_PAYMENT_TTL_MINUTES)


def is_paid(order: typing.Any) -> bool:
    """A payment for this order ever succeeded. Status "paid" still counts: it
    is set only together with paidAt today, and older orders were marked paid
    from the status menu before payments were recorded (2026-10-23).

    "Ever paid", not "paid and kept": a refund leaves paidAt as the record of
    when money came in. Refunded and cancelled orders can't be sent to
    production anyway (customer.py's _NOT_SENDABLE is checked first)."""
    return getattr(order, "paidAt", None) is not None or getattr(order, "status", None) == "paid"


# Payment-row lookups. Still right after paidAt (a succeeded row is what
# writes paidAt); they take a transaction client where a caller must see its
# own uncommitted writes, which is why they weren't folded into is_paid.
async def has_succeeded_payment(order_id: str, client: typing.Any = None) -> bool:
    target_db = client or db
    return await target_db.payment.find_first(where={"orderId": order_id, "status": "succeeded"}) is not None


async def has_pending_payment(order_id: str, client: typing.Any = None, now: typing.Optional[datetime] = None) -> bool:
    """A checkout still in flight: a pending payment younger than the TTL."""
    target_db = client or db
    return await target_db.payment.find_first(
        where={"orderId": order_id, "status": "pending", "createdAt": {"gte": _stale_before(now)}}
    ) is not None


async def expire_stale_pending_payments(order_id: str, client: typing.Any = None, now: typing.Optional[datetime] = None) -> int:
    """Mark pending payments older than the TTL failed, so they are neither
    reused for a new checkout nor treated as in flight. Returns how many."""
    target_db = client or db
    return await target_db.payment.update_many(
        where={"orderId": order_id, "status": "pending", "createdAt": {"lt": _stale_before(now)}},
        data={"status": "failed"},
    )


# Paid outside the gateway, so nothing confirms the money automatically:
# staff record it (POST .../payments/manual) or send with a reason (#479).
OFFLINE_PAYMENT_METHODS = ("bank_transfer", "pay_later")


def _payment_method(order: typing.Any) -> typing.Optional[str]:
    method = getattr(order, "paymentMethod", None)
    method = getattr(method, "value", method)
    return str(method) if method is not None else None


def can_override_unpaid(order: typing.Any) -> bool:
    """Staff may send this unpaid order to production anyway, with a written
    reason (#479, owner decision 2026-12-12): a bank transfer or Pay Later
    order that skipped review, e.g. a trusted account on credit terms.

    Never an unpaid card/UPI order (the gateway confirms those; Pavan
    2026-09-09: no override) and never an order submitted for review (it
    goes once the customer accepted and paid the quote)."""
    return (
        not is_paid(order)
        and getattr(order, "reviewBeforePayment", False) is not True
        and _payment_method(order) in OFFLINE_PAYMENT_METHODS
    )


def production_block_reason(order: typing.Any) -> typing.Optional[str]:
    """Why this order can't go to production yet, or None if it can."""
    # A later status alone proves nothing: staff can move an unpaid card
    # order straight to confirmed/in_production.
    if is_paid(order):
        return None
    if getattr(order, "reviewBeforePayment", False) is True:
        return (
            f"Order {order.orderNumber} was submitted for review: it goes to production once "
            "the customer has accepted the quote and the payment is confirmed."
        )
    method = _payment_method(order)
    if is_gateway_method(method):
        return (
            f"Order {order.orderNumber} is paid by {method}: it goes to production "
            "once the payment is confirmed."
        )
    if method in OFFLINE_PAYMENT_METHODS:
        # Until 2026-12-12 these went through unpaid, with only a note in the
        # handoff email (#479).
        return (
            f"Order {order.orderNumber} is paid by {method.replace('_', ' ')} and no payment is recorded yet: "
            "record the payment, or send it to production with a reason."
        )
    return None
