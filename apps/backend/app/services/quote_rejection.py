"""Rejecting a quote (#376): a reason is required, it is kept for audit, and
our team hears about it.

Workflow (docs/contracts/orders.md section 6):
- The customer (or staff, on the customer's behalf) rejects a sent quote,
  choosing a reason and optionally explaining. The reason is required.
- Every line of the quote moves to `rejected` (final for that quote).
- The reason is appended to each line's internal notes, so it shows wherever
  staff see the quote, and an `activity_logs` row ("quote_rejected") keeps the
  history: who, when, why, which order/project.
- An order the quote was made for stays where it was (e.g. `placed` for a
  review-before-payment order). Staff revise and send a new quote for it, or
  cancel the order; nothing is charged in between.
- Our team is emailed (best-effort; the support address must be set).
"""

import logging
import typing

from fastapi import HTTPException, status
from prisma import Json

from app.api.core.db import db

logger = logging.getLogger("uvicorn")

REJECTION_REASONS: typing.Dict[str, str] = {
    "price_too_high": "Price too high",
    "lead_time_too_long": "Lead time too long",
    "requirements_changed": "Requirements changed",
    "ordered_elsewhere": "Ordered elsewhere",
    "other": "Other",
}
MAX_REASON_TEXT = 1000


def validate_rejection(reason_code: typing.Optional[str], reason: typing.Optional[str]) -> typing.Tuple[str, str, str]:
    """Returns (code, label, text) or raises 400."""
    if reason_code not in REJECTION_REASONS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Choose a reason for rejecting this quote: " + ", ".join(REJECTION_REASONS.values()) + ".",
        )
    text = (reason or "").strip()[:MAX_REASON_TEXT]
    if reason_code == "other" and not text:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tell us briefly why you're rejecting this quote.")
    return reason_code, REJECTION_REASONS[reason_code], text


def rejection_note(label: str, text: str, by_customer: bool) -> str:
    who = "customer" if by_customer else "staff"
    return f"Rejected by {who} — {label}" + (f": {text}" if text else "")


async def record_rejection(
    items: typing.Sequence[typing.Any],
    *,
    reason_code: str,
    label: str,
    text: str,
    actor_id: typing.Optional[str],
    by_customer: bool,
    group_id: typing.Optional[str] = None,
) -> None:
    """After the lines are set to rejected: notes, audit row, team email.
    The status change has already succeeded, so a failure here is logged,
    never raised."""
    note = rejection_note(label, text, by_customer)
    first = items[0]
    try:
        for item in items:
            current = getattr(item, "internalNotes", None) or ""
            await db.quotelineitem.update(
                where={"id": item.id},
                data={"internalNotes": f"{current}\n{note}" if current else note},
            )
        await db.activitylog.create(data=typing.cast(typing.Any, {
            "action": "quote_rejected",
            "quoteLineId": first.id,
            "orderId": getattr(first, "orderId", None),
            "projectId": getattr(first, "projectId", None),
            "userId": actor_id,
            "details": Json({
                "reasonCode": reason_code, "reasonLabel": label, "reason": text,
                "by": "customer" if by_customer else "staff",
                "quoteGroupId": group_id, "quoteLineIds": [i.id for i in items],
            }),
        }))
    except Exception as e:
        logger.error(f"Quote {group_id or first.id} rejected, but recording the reason failed: {e}")

    try:
        from app.services.email import send_email_async
        from app.services.email_identity import support_identity
        address, name, _ = await support_identity()
        if address:
            await send_email_async(
                to=address,
                subject=f"Quote rejected — {label}",
                body=(
                    f"A quote was rejected ({len(items)} part{'s' if len(items) != 1 else ''}).\n\n"
                    f"{note}\n\n"
                    + (f"Order: {first.orderId}\n" if getattr(first, "orderId", None) else "")
                    + "Revise and send a new quote, or cancel the order, from the staff dashboard."
                ),
                from_address=address, from_name=name,
            )
        else:
            logger.warning(f"Quote {group_id or first.id} rejected ({label}); no support address set to notify the team")
    except Exception as e:
        logger.error(f"Quote {group_id or first.id} rejected, but notifying the team failed: {e}")
