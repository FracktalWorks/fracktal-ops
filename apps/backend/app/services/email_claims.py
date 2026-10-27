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
from datetime import datetime


def account_created_at(current_user: typing.Optional[dict]) -> typing.Optional[datetime]:
    return (current_user or {}).get("createdAt")


def email_claim_window(current_user: typing.Optional[dict]) -> typing.Optional[dict]:
    """A Prisma `createdAt` filter limiting email-matched records to those made
    since the account, or None: no email claim at all."""
    since = account_created_at(current_user)
    return {"gte": since} if since else None


def may_claim_by_email(current_user: typing.Optional[dict], record_created_at: typing.Optional[datetime]) -> bool:
    since = account_created_at(current_user)
    return bool(since and record_created_at and record_created_at >= since)
