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

import typing
from datetime import datetime, timezone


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
