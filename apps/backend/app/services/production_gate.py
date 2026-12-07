"""May an order go to production (the factory floor) yet?

One rule for both POST .../send-to-production and the order page, which used
to offer Send to Production for an approved-but-unpaid order and then show a
browser alert when the server refused it (found 2026-10-23, FW-1A16767E387).

- A review-before-payment order goes only once it is paid.
- A card/UPI order goes only once the gateway has confirmed the payment.
- bank_transfer / pay_later orders that skipped review are not blocked (an
  owner decision, 2026-09-09); the handoff email flags them unpaid. Staff can
  record their payment with POST .../payments/manual.

"Paid" means `orders.paidAt`, written with the succeeded Payment row (the
gateway webhook and a recorded payment both write one), not the order's
status. The status says "paid" only until the order moves on: FW-1A16767E387,
paid and sent, then read "Waiting for payment" at In Production (2026-10-26),
and a paid order moved to Confirmed from the status menu could never be sent.
"""

import typing

from app.api.core.db import db
from app.services.payments import is_gateway_method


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


async def has_pending_payment(order_id: str, client: typing.Any = None) -> bool:
    target_db = client or db
    return await target_db.payment.find_first(where={"orderId": order_id, "status": "pending"}) is not None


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
    if is_gateway_method(getattr(order, "paymentMethod", None)):
        return (
            f"Order {order.orderNumber} is paid by {order.paymentMethod}: it goes to production "
            "once the payment is confirmed."
        )
    return None
