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


def is_unprintable(item: typing.Any) -> bool:
    """Canonical check for whether an OrderItem or QuoteLineItem is unprintable.

    Reads only structured flags and reason codes (cannotPrint=True, reasonCode/reviewCode/reviewReason
    in ('cannot_print', 'unprintable'), or configJson.cannotPrint=True). Never searches free-text notes.
    """
    if not item:
        return False
    if getattr(item, "cannotPrint", False) is True:
        return True
    reason_code = getattr(item, "reasonCode", None) or getattr(item, "reviewCode", None)
    if reason_code in ("cannot_print", "unprintable"):
        return True
    if getattr(item, "reviewReason", None) in ("cannot_print", "unprintable"):
        return True
    cfg = getattr(item, "configJson", None)
    if isinstance(cfg, dict) and cfg.get("cannotPrint") is True:
        return True
    if isinstance(item, dict):
        if item.get("cannotPrint") is True:
            return True
        if item.get("reasonCode") in ("cannot_print", "unprintable") or item.get("reviewReason") in ("cannot_print", "unprintable"):
            return True
        item_cfg = item.get("configJson")
        if isinstance(item_cfg, dict) and item_cfg.get("cannotPrint") is True:
            return True
    return False
