"""Draft orders ("Awaiting checkout", status model_confirmed) that go stale (#397).

Confirming parts makes a draft order; it stays listed until checked out. Two
ways it goes stale:
- it has no parts left (all removed at checkout, or a failed confirm), so it
  is noise, never an order: hidden from the customer's list;
- the quote lines it was priced from have expired (quotes are valid 30 days),
  so its total is no longer a price we stand behind: labelled, and refused at
  checkout -- unless it is a review-before-payment submission, where our
  engineers set the final price anyway.
"""

import logging
import typing
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


def _aware(value: typing.Any) -> typing.Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def prices_expired_at(quote_lines: typing.Iterable[typing.Any],
                      now: typing.Optional[datetime] = None) -> typing.Optional[datetime]:
    """The earliest past expiry among these quote lines, or None if every
    price is still valid (or carries no expiry)."""
    now = now or datetime.now(timezone.utc)
    expired = [e for e in (_aware(getattr(q, "expiresAt", None)) for q in quote_lines if q) if e and e < now]
    return min(expired) if expired else None


def has_parts(order: typing.Any) -> bool:
    return bool(getattr(order, "items", None))


# ── Closing drafts (#574 item 5, owner decision 2026-12-12) ──────────────────
#
# A draft closes when its quoted prices expire (quotes are valid 30 days), or
# when the customer discards it. Closed = status cancelled, with the reason in
# the activity log. No order-cancelled email: it was never an order. Its parts
# are freed (as removing a part does), so they can be ordered again, and its
# files then age out under the normal retention rule for cancelled orders.
# Closed drafts are left out of the default order lists (owner, 2026-12-14);
# staff see them under the Cancelled filter.

def _db() -> typing.Any:
    from app.api.core.db import db
    return db


DRAFT_CLOSED_ACTION = "draft_closed"
REASON_EXPIRED = "expired draft"
REASON_DISCARDED = "discarded by customer"
# How long a quoted price is valid (pricing.py sets each line's expiresAt
# from it). A draft with no line carrying an expiry closes this long after
# it was made.
QUOTE_VALIDITY_DAYS = 30
DRAFT_MAX_AGE_DAYS = QUOTE_VALIDITY_DAYS


def draft_expired_at(order: typing.Any, quote_lines: typing.Iterable[typing.Any],
                     now: typing.Optional[datetime] = None) -> typing.Optional[datetime]:
    """When this draft stopped being a price we stand behind, or None if it
    still is: its earliest expired quote line; with no expiry on any line,
    DRAFT_MAX_AGE_DAYS after it was created."""
    now = now or datetime.now(timezone.utc)
    lines = [q for q in quote_lines if q]
    if any(_aware(getattr(q, "expiresAt", None)) for q in lines):
        return prices_expired_at(lines, now)
    created = _aware(getattr(order, "createdAt", None))
    if created is None:
        return None
    limit = created + timedelta(days=DRAFT_MAX_AGE_DAYS)
    return limit if limit < now else None


class DraftNotOpen(Exception):
    """The order is no longer a draft: it was checked out, paid or closed."""


async def close_draft(order_id: str, *, reason: str, actor_id: typing.Optional[str] = None,
                      details: typing.Optional[dict] = None, client: typing.Any = None) -> None:
    """Cancel one draft (status model_confirmed) under its row lock.

    Raises DraftNotOpen if checkout, a payment or another close moved it on
    first. Its order items stay as the record of what was in it, but each
    lets go of its quote line, and the line goes back to draft and off the
    order: OrderItem.quoteLineId is unique, so a held line could never be
    ordered again. No email is sent.
    """
    from prisma import Json
    from app.services.payments.service import _lock_order

    async with (client or _db()).tx() as tx:
        await _lock_order(tx, order_id)
        order = await tx.order.find_unique(where={"id": order_id}, include={"items": True})
        if order is None or str(getattr(order, "status", "")) != "model_confirmed":
            raise DraftNotOpen(order_id)
        released = []
        for item in order.items or []:
            if getattr(item, "quoteLineId", None):
                released.append(item.quoteLineId)
                await tx.orderitem.update(
                    where={"id": item.id},
                    data=typing.cast(typing.Any, {"quoteLine": {"disconnect": True}}),
                )
        for line in await tx.quotelineitem.find_many(where={"orderId": order_id}):
            await tx.quotelineitem.update(
                where={"id": line.id},
                data=typing.cast(typing.Any, {"status": "draft", "order": {"disconnect": True}}),
            )
        await tx.order.update(where={"id": order_id}, data=typing.cast(typing.Any, {"status": "cancelled"}))
        await tx.activitylog.create(
            data=typing.cast(typing.Any, {
                "orderId": order_id,
                "userId": actor_id,
                "action": DRAFT_CLOSED_ACTION,
                "details": Json({"reason": reason, "releasedQuoteLines": released, **(details or {})}),
            })
        )


async def close_expired_drafts(*, order_ids: typing.Optional[typing.List[str]] = None,
                               now: typing.Optional[datetime] = None, dry_run: bool = False,
                               limit: int = 500, client: typing.Any = None) -> typing.List[str]:
    """Close every draft whose prices have expired (all drafts, or only
    order_ids). Returns the ids closed, or that would be on a dry run. One
    failure is logged and skipped; it never stops the rest."""
    db = client or _db()
    now = now or datetime.now(timezone.utc)
    where: typing.Dict[str, typing.Any] = {"status": "model_confirmed"}
    if order_ids is not None:
        if not order_ids:
            return []
        where["id"] = {"in": list(order_ids)}
    drafts = await db.order.find_many(where=typing.cast(typing.Any, where), take=limit, order={"createdAt": "asc"})
    if not drafts:
        return []
    lines_by_order: typing.Dict[str, list] = {}
    for line in await db.quotelineitem.find_many(where={"orderId": {"in": [d.id for d in drafts]}}):
        lines_by_order.setdefault(line.orderId, []).append(line)

    closed: typing.List[str] = []
    for draft in drafts:
        expired = draft_expired_at(draft, lines_by_order.get(draft.id, []), now)
        if expired is None:
            continue
        if dry_run:
            closed.append(draft.id)
            continue
        try:
            await close_draft(draft.id, reason=REASON_EXPIRED, details={"pricesExpiredAt": expired.isoformat()},
                              client=db)
            closed.append(draft.id)
        except DraftNotOpen:
            continue
        except Exception as e:  # one bad row must not stop the rest
            logger.error(f"Failed to close expired draft {draft.id}: {e}")
    return closed


async def closed_draft_ids(client: typing.Any = None) -> typing.List[str]:
    """Orders closed as drafts: left out of the default order lists."""
    rows = await (client or _db()).activitylog.find_many(where={"action": DRAFT_CLOSED_ACTION})
    return list({r.orderId for r in rows if getattr(r, "orderId", None)})
