"""Dates shown to people are in Indian time.

The rule: the database stores UTC; anything shown to a person (a customer,
staff, or the factory) is IST. Format a stored datetime through this module
rather than calling strftime on it directly: a time between 00:00 and 05:30
IST is still the previous day in UTC, so an order placed at 00:30 IST on
24 Dec would otherwise print as 23 Dec.

Logs, file names and ISO strings sent to the frontend stay in UTC; the
frontend converts those itself.
"""

from datetime import datetime, timedelta, timezone

# India has no daylight saving, so a fixed offset is exact.
IST = timezone(timedelta(hours=5, minutes=30))


def as_ist(dt: datetime) -> datetime:
    """`dt` in Indian time. A naive datetime is taken to be UTC (Prisma
    returns aware UTC datetimes; tests and fixtures sometimes pass naive)."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def format_ist_date(dt: datetime) -> str:
    """The day `dt` falls on in India, as "24 Dec 2026"."""
    return f"{as_ist(dt):%d %b %Y}"
