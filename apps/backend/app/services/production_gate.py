"""May an order go to production (the factory floor) yet?

One rule for both POST .../send-to-production and the order page, which used
to offer Send to Production for an approved-but-unpaid order and then show a
browser alert when the server refused it (found 2026-10-23, FW-1A16767E387).

- A review-before-payment order goes only once it is paid.
- A card/UPI order goes only once the gateway has confirmed the payment.
- bank_transfer / pay_later orders that skipped review are not blocked (an
  owner decision, 2026-09-09); the handoff email flags them unpaid. Staff can
  record their payment with POST .../payments/manual.
"""

import typing

from app.services.payments import is_gateway_method


def production_block_reason(order: typing.Any) -> typing.Optional[str]:
    """Why this order can't go to production yet, or None if it can."""
    # Exactly "paid", as before: staff can move an unpaid card order straight
    # to confirmed/in_production, so a later status proves nothing.
    if order.status == "paid":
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
