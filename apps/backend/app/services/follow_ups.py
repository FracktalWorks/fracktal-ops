"""Orders and quotes waiting on the customer (#592, owner decision 2026-12-14).

The order loop: the customer submits parts, we quote (our standard is 2-5
business days), then the customer accepts and pays. This lists everything
where the next move is the customer's, so staff can chase it:

- a quote we sent for a submitted order (review stage quote_sent);
- a staff quote sent on its own, with no order;
- an accepted order that isn't paid, including a checkout whose payment
  was never completed (quote_approved / pending_payment, no paidAt).

An entry needs a follow-up once it has waited FOLLOW_UP_BUSINESS_DAYS
business days (Mon-Fri, Indian time) without a reply. Nothing is closed
automatically: staff chase the customer or close the order by hand.
Customer reminder emails will reuse this list once #466 lands.
"""

import typing
from datetime import datetime, timedelta, timezone

from app.services.review_stage import QUOTE_SENT, review_stage

# India has no daylight saving, so a fixed offset is exact.
IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_FOLLOW_UP_BUSINESS_DAYS = 3
LIMIT = 500

KIND_QUOTE_SENT = "quote_sent"            # customer: accept or reject our quote
KIND_STANDALONE_QUOTE = "standalone_quote"  # customer: reply to a quote with no order yet
KIND_ACCEPTED_UNPAID = "accepted_unpaid"  # customer: pay

_SENT_STATUSES = ("sent", "viewed")


def _aware(value: typing.Any) -> typing.Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def business_days_between(start: datetime, end: datetime) -> int:
    """Business days (Mon-Fri) that have started since `start`, in Indian
    time: the day it happened doesn't count, every later weekday up to and
    including `end`'s does. Sent Monday, it is 1 on Tuesday and 3 on
    Thursday; sent Friday, it is 1 on Monday."""
    first = _aware(start).astimezone(IST).date()
    last = _aware(end).astimezone(IST).date()
    if last <= first:
        return 0
    days = (last - first).days
    weeks, rest = divmod(days, 7)
    count = weeks * 5
    for offset in range(1, rest + 1):
        if (first + timedelta(days=offset)).weekday() < 5:
            count += 1
    return count


async def follow_up_threshold() -> int:
    """FOLLOW_UP_BUSINESS_DAYS from the engine settings, else 3."""
    from app.services.config import get_config

    try:
        config = await get_config()
        value = int(float(config.get("settings", {}).get("FOLLOW_UP_BUSINESS_DAYS", DEFAULT_FOLLOW_UP_BUSINESS_DAYS)))
        return value if value >= 1 else DEFAULT_FOLLOW_UP_BUSINESS_DAYS
    except Exception:
        return DEFAULT_FOLLOW_UP_BUSINESS_DAYS


def _latest(values: typing.Iterable[typing.Any]) -> typing.Optional[datetime]:
    found = [v for v in (_aware(x) for x in values) if v]
    return max(found) if found else None


def _earliest(values: typing.Iterable[typing.Any]) -> typing.Optional[datetime]:
    found = [v for v in (_aware(x) for x in values) if v]
    return min(found) if found else None


def _sent_at(line: typing.Any) -> typing.Optional[datetime]:
    """When the customer last got this quote. sentAt is the FIRST send
    (quotes.py keeps it on a re-send); a re-send moves statusUpdatedAt, and
    while a line is sent nothing else does."""
    return _latest([getattr(line, "sentAt", None), getattr(line, "statusUpdatedAt", None)])


def _iso(value: typing.Optional[datetime]) -> typing.Optional[str]:
    return value.isoformat() if value else None


def _quote_value(lines: typing.Iterable[typing.Any]) -> float:
    return round(sum((getattr(q, "calculatedPrice", 0) or 0.0) * (getattr(q, "quantity", 1) or 1) for q in lines), 2)


def _order_contact(order: typing.Any) -> dict:
    from app.services.customer_snapshot import resolve_order_customer_identity

    who = resolve_order_customer_identity(order)
    return {"name": who["name"], "company": who["company"], "email": who["email"], "phone": who["phone"]}


def _line_contact(line: typing.Any) -> dict:
    customer = getattr(line, "customer", None)
    project = getattr(line, "project", None)
    return {
        "name": getattr(customer, "name", None) or getattr(project, "customerName", None),
        "company": getattr(customer, "company", None),
        "email": getattr(customer, "email", None) or getattr(project, "customerEmail", None),
        "phone": getattr(customer, "phone", None),
    }


async def waiting_on_customer(client: typing.Any = None, now: typing.Optional[datetime] = None,
                              threshold: typing.Optional[int] = None) -> dict:
    """Everything waiting on the customer, follow-ups first, then the
    longest wait first: {"items": [...], "truncated": bool}. truncated: a
    query hit LIMIT rows (newest kept), so older entries may be missing."""
    if client is None:
        from app.api.core.db import db as client
    now = now or datetime.now(timezone.utc)
    if threshold is None:
        threshold = await follow_up_threshold()
    entries: typing.List[dict] = []

    def entry(kind: str, since: typing.Optional[datetime], **fields: typing.Any) -> dict:
        waited = business_days_between(since, now) if since else 0
        expires = fields.pop("quoteExpiresAt", None)
        return {
            "kind": kind,
            "waitingSince": _iso(since),
            "businessDaysWaiting": waited,
            "needsFollowUp": since is not None and waited >= threshold,
            "quoteExpiresAt": _iso(expires),
            "quoteExpired": bool(expires and expires < now),
            **fields,
        }

    truncated = False

    def capped(rows: list) -> list:
        nonlocal truncated
        if len(rows) >= LIMIT:
            truncated = True
        return rows

    # 1. Quotes we sent for a submitted order: the customer accepts or rejects.
    # Start from the sent lines, so orders still waiting on us never count
    # toward the cap.
    sent_lines = capped(await client.quotelineitem.find_many(
        where={"orderId": {"not": None}, "sentAt": {"not": None}, "status": {"in": list(_SENT_STATUSES)}},
        order={"sentAt": "desc"}, take=LIMIT,
    ))
    if sent_lines:
        lines_by_order: typing.Dict[str, list] = {}
        for line in sent_lines:
            lines_by_order.setdefault(line.orderId, []).append(line)
        submitted = await client.order.find_many(
            where={"id": {"in": list(lines_by_order)}, "status": "placed", "reviewBeforePayment": True},
            include={"customer": True},
        )
        for order in submitted:
            live = lines_by_order.get(order.id, [])
            if review_stage(order, live) != QUOTE_SENT:
                continue
            entries.append(entry(
                KIND_QUOTE_SENT, _latest(_sent_at(q) for q in live),
                orderId=order.id, orderNumber=order.orderNumber, href=f"/dashboard/orders/{order.id}",
                customer=_order_contact(order), total=_quote_value(live),
                quoteExpiresAt=_earliest(getattr(q, "expiresAt", None) for q in live),
            ))

    # 2. Accepted (or checkout started) but not paid: the customer pays.
    unpaid = capped(await client.order.find_many(
        where={"status": {"in": ["quote_approved", "pending_payment"]}, "paidAt": None, "sentToProductionAt": None},
        include={"customer": True}, order={"createdAt": "desc"}, take=LIMIT,
    ))
    if unpaid:
        accepted: typing.Dict[str, list] = {}
        for line in await client.quotelineitem.find_many(
            where={"orderId": {"in": [o.id for o in unpaid]}, "status": "accepted"},
        ):
            accepted.setdefault(line.orderId, []).append(line)
        for order in unpaid:
            lines = accepted.get(order.id, [])
            since = _latest(getattr(q, "statusUpdatedAt", None) for q in lines) or _aware(getattr(order, "updatedAt", None))
            entries.append(entry(
                KIND_ACCEPTED_UNPAID, since,
                orderId=order.id, orderNumber=order.orderNumber, href=f"/dashboard/orders/{order.id}",
                customer=_order_contact(order), total=getattr(order, "totalAmount", None),
                orderStatus=str(order.status),
                # An expired price can't be paid: staff re-quote first.
                quoteExpiresAt=_earliest(getattr(q, "expiresAt", None) for q in lines),
            ))

    # 3. Staff quotes sent on their own (no order yet): one entry per quote.
    standalone = capped(await client.quotelineitem.find_many(
        where={"orderId": None, "sentAt": {"not": None}, "status": {"in": list(_SENT_STATUSES)}},
        include={"customer": True, "project": True}, order={"sentAt": "desc"}, take=LIMIT,
    ))
    groups: typing.Dict[str, list] = {}
    for line in standalone:
        groups.setdefault(getattr(line, "quoteGroupId", None) or line.id, []).append(line)
    for group_id, lines in groups.items():
        first = lines[0]
        entries.append(entry(
            KIND_STANDALONE_QUOTE, _latest(_sent_at(q) for q in lines),
            quoteId=group_id, href=f"/dashboard/quote/{first.id}",
            customer=_line_contact(next((q for q in lines if getattr(q, "customer", None)), first)),
            total=_quote_value(lines), parts=len(lines),
            quoteExpiresAt=_earliest(getattr(q, "expiresAt", None) for q in lines),
        ))

    entries.sort(key=lambda e: (not e["needsFollowUp"], e["waitingSince"] or "9999"))
    return {"items": entries, "truncated": truncated}
