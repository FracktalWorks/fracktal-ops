"""Where a review-before-payment order is in the quote loop.

Email isn't sent yet (SMTP comes later, #395), so the app itself has to tell
staff which submitted orders still need a quote and tell customers when
their quote is ready (2026-10-16 customer <-> staff flow review).

Only for an order submitted for review that hasn't been accepted yet
(status 'placed'). Staff quote lines are the ones that were sent (sentAt);
the customer's own priced lines on the order never are.
"""

import typing

NEEDS_QUOTE = "needs_quote"        # staff: build and send a quote
QUOTE_SENT = "quote_sent"          # customer: accept or reject it in My Quotes
QUOTE_REJECTED = "quote_rejected"  # staff: revise and resend, or cancel


NEEDS_QUOTE_STAGES = frozenset({NEEDS_QUOTE, QUOTE_REJECTED})


def review_stage(order: typing.Any, quote_lines: typing.Iterable[typing.Any]) -> typing.Optional[str]:
    if not getattr(order, "reviewBeforePayment", False) or str(getattr(order, "status", "")) != "placed":
        return None
    sent = [q for q in quote_lines if getattr(q, "sentAt", None) is not None]
    statuses = {str(getattr(q, "status", "")) for q in sent}
    if statuses & {"sent", "viewed"}:
        return QUOTE_SENT
    if "rejected" in statuses:
        return QUOTE_REJECTED
    return NEEDS_QUOTE


def order_needs_staff_quote(
    order: typing.Any,
    quote_lines: typing.Optional[typing.Iterable[typing.Any]] = None,
) -> bool:
    """Canonical rule: submitted review-before-payment order awaiting staff quote."""
    if getattr(order, "reviewBeforePayment", False) is not True:
        return False
    if str(getattr(order, "status", "")) != "placed":
        return False
    stage = (
        review_stage(order, quote_lines)
        if quote_lines is not None
        else getattr(order, "reviewStage", None)
    )
    return stage in NEEDS_QUOTE_STAGES



CANNOT_PRINT = "cannot_print"


def is_unprintable(item: typing.Any) -> bool:
    """True when staff marked this order item Cannot Print.

    That is stored as ``OrderItem.reviewReason == "cannot_print"`` (#475).
    Free-text notes never count. Quote lines carry no such marker: a part
    left out of a quote simply has no accepted line. Takes a model or the
    dict the API builds from one.
    """
    reason = item.get("reviewReason") if isinstance(item, dict) else getattr(item, "reviewReason", None)
    return reason == CANNOT_PRINT
