"""May an order go to production (the factory floor) yet?

One rule for both POST .../send-to-production and the order page, which used
to offer Send to Production for an approved-but-unpaid order and then show a
browser alert when the server refused it (found 2026-10-23, FW-1A16767E387).

- A review-before-payment order goes only once it is paid.
- A card/UPI order goes only once the gateway has confirmed the payment.
- bank_transfer / pay_later orders that skipped review are not blocked (an
  owner decision, 2026-09-09); the handoff email flags them unpaid. Staff can
  record their payment with POST .../payments/manual.

"Paid" means a succeeded Payment row (the gateway webhook and a recorded
payment both write one), not the order's status. The status says "paid" only
until the order moves on: FW-1A16767E387, paid and sent, then read "Waiting
for payment" at In Production (2026-10-26), and a paid order moved to
Confirmed from the status menu could never be sent.
"""

import os
import typing
from datetime import datetime, timedelta, timezone

from app.api.core.db import db
from app.services.payments import is_gateway_method

PENDING_PAYMENT_TTL_MINUTES = int(os.environ.get("PENDING_PAYMENT_TTL_MINUTES", "30"))


def is_pending_payment_active(
    payment: typing.Any,
    *,
    now: typing.Optional[datetime] = None,
    ttl_minutes: typing.Optional[int] = None,
) -> bool:
    """Return True if a Payment row is pending and has not exceeded the pending TTL."""
    if payment is None:
        return False
    payment_status = getattr(payment, "status", None)
    if isinstance(payment_status, str) and payment_status != "pending":
        return False
    created_at = getattr(payment, "createdAt", None)
    if not isinstance(created_at, datetime):
        # Minimal test mocks or legacy rows without createdAt are treated as active.
        return True
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    created_utc = created_at.replace(tzinfo=timezone.utc) if created_at.tzinfo is None else created_at
    window = timedelta(minutes=ttl_minutes if ttl_minutes is not None else PENDING_PAYMENT_TTL_MINUTES)
    return (current - created_utc) < window


async def has_succeeded_payment(order_id: str, client: typing.Any = None) -> bool:
    target_db = client or db
    return await target_db.payment.find_first(where={"orderId": order_id, "status": "succeeded"}) is not None


async def has_pending_payment(
    order_id: str,
    client: typing.Any = None,
    now: typing.Optional[datetime] = None,
) -> bool:
    target_db = client or db
    payments = await target_db.payment.find_many(where={"orderId": order_id, "status": "pending"})
    return any(is_pending_payment_active(p, now=now) for p in (payments or []))


async def has_stale_pending_payment(
    order_id: str,
    client: typing.Any = None,
    now: typing.Optional[datetime] = None,
) -> bool:
    target_db = client or db
    payments = await target_db.payment.find_many(where={"orderId": order_id, "status": "pending"})
    if not payments:
        return False
    return not any(is_pending_payment_active(p, now=now) for p in payments)


async def expire_stale_pending_payments(
    order_id: str,
    client: typing.Any = None,
    now: typing.Optional[datetime] = None,
) -> int:
    """Mark expired pending Payment rows as failed so stale intents do not block recalls."""
    target_db = client or db
    payments = await target_db.payment.find_many(where={"orderId": order_id, "status": "pending"})
    stale_ids = [
        p.id for p in (payments or [])
        if getattr(p, "id", None) and not is_pending_payment_active(p, now=now)
    ]
    if not stale_ids:
        return 0
    return await target_db.payment.update_many(
        where={"id": {"in": stale_ids}, "status": "pending"},
        data={"status": "failed"},
    )


def production_block_reason(order: typing.Any, paid: bool = False) -> typing.Optional[str]:
    """Why this order can't go to production yet, or None if it can.
    `paid`: the order has a succeeded payment (has_succeeded_payment)."""
    # A later status alone proves nothing: staff can move an unpaid card
    # order straight to confirmed/in_production.
    if paid or order.status == "paid":
        return None
    if getattr(order, "reviewBeforePayment", False) is True:
        return (
            f"Order {order.orderNumber} was submitted for review: it goes to production once "
            "the customer has accepted the quote and the payment is confirmed."
        )
    if is_gateway_method(order.paymentMethod):
        return (
            f"Order {order.orderNumber} is paid by {order.paymentMethod}: it goes to production "
            "once the payment is confirmed."
        )
    return None
