"""Which records a customer account may claim by email address alone.

Guest orders, quotes and projects carry the customer's email but no account.
A logged-in customer used to own every one of them whose email matched their
account's. But registering doesn't prove the address is yours (there is no
verification email), so anyone could register with a guest customer's email
and read their orders (name, phone, address), and accept or reject their
quotes (found by the 2026-10-26 audit).

An email match now counts only for records made after the account existed:
someone with an account who checks out without logging in still finds that
order, but a new account made with another person's address sees nothing that
was there before it. Older guest records need a verified claim (email), which
is not built yet.
"""

import typing
from datetime import datetime, timezone

from app.services.customer_snapshot import (
    normalize_customer_email,
    resolve_order_customer_identity,
)


def account_created_at(current_user: typing.Optional[dict]) -> typing.Optional[datetime]:
    raw = (current_user or {}).get("createdAt")
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return None
    return None


def email_claim_window(current_user: typing.Optional[dict]) -> typing.Optional[dict]:
    """A Prisma `createdAt` filter limiting email-matched records to those made
    since the account, or None: no email claim at all."""
    since = account_created_at(current_user)
    return {"gte": since} if since else None


def may_claim_by_email(
    current_user: typing.Optional[dict],
    record_created_at: typing.Optional[typing.Union[datetime, str]],
) -> bool:
    since = account_created_at(current_user)
    if not since or not record_created_at:
        return False
    if isinstance(record_created_at, str):
        try:
            record_created_at = datetime.fromisoformat(record_created_at.replace("Z", "+00:00"))
        except Exception:
            return False
    if since.tzinfo is not None and record_created_at.tzinfo is None:
        record_created_at = record_created_at.replace(tzinfo=timezone.utc)
    elif since.tzinfo is None and record_created_at.tzinfo is not None:
        since = since.replace(tzinfo=timezone.utc)
    return record_created_at >= since


def is_guest_order_owner(order: typing.Any, current_user: typing.Optional[dict]) -> bool:
    """Return True when `current_user` is the real owner of an unlinked guest order
    (`order.userId is None`) via case-insensitive email match within the account's claim window.
    """
    if not current_user or not order:
        return False
    if getattr(order, "userId", None) is not None:
        return False
    caller_email = normalize_customer_email(current_user.get("email") or "")
    if not caller_email:
        return False
    if not may_claim_by_email(current_user, getattr(order, "createdAt", None)):
        return False
    order_emails = {
        normalize_customer_email(getattr(order, "contactEmail", None)),
        normalize_customer_email(getattr(getattr(order, "customer", None), "email", None)),
        normalize_customer_email(resolve_order_customer_identity(order).get("email")),
    }
    order_emails.discard("")
    return caller_email in order_emails
