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

An email match also needs the caller to be the only account with that address
in any letter case (sole_account_for_email). Accounts that differ only by case
could be made before emails were normalised (#683); neither of them owns the
address, so neither claims anything by email. Records linked by account id
are unaffected.
"""

import logging
import typing
from datetime import datetime

from app.api.core.request_context import get_request_id
from app.services.customer_snapshot import (
    email_match_filter,
    normalize_customer_email,
    resolve_order_customer_identity,
    same_email,
)

logger = logging.getLogger(__name__)

# Where sole_account_for_email keeps its answer on the request's current_user
# dict, so it runs one query per request however many records are checked.
# The answer is stored with the request id, account id and email it was
# worked out for, and reused only while all three still match: a dict that
# outlives one request (a test's overridden current_user), or whose id or
# email changed, is looked up again.
_SOLE_ACCOUNT_KEY = "_soleAccountForEmail"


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


async def sole_account_for_email(db: typing.Any, current_user: typing.Optional[dict]) -> bool:
    """True when the caller's account is the only one with its email in any
    letter case. Every email-based claim (guest orders, quotes, projects)
    needs it. One query per request: the answer is kept on current_user.
    Fails closed: if the users table can't be read, no email claim holds."""
    if not current_user:
        return False
    email = normalize_customer_email(current_user.get("email"))
    caller_id = str(current_user.get("id") or current_user.get("sub") or "")
    # Outside a request ("-") there is no request to scope the answer to.
    request_id = get_request_id()
    scope = (request_id, caller_id, email)
    cached = current_user.get(_SOLE_ACCOUNT_KEY)
    if (request_id != "-" and isinstance(cached, dict) and cached.get("scope") == scope
            and isinstance(cached.get("sole"), bool)):
        return cached["sole"]
    sole = False
    if email and caller_id:
        try:
            rows = await db.user.find_many(where={"email": email_match_filter(email)}, take=10)
            accounts = [u for u in rows if same_email(getattr(u, "email", None), email)]
            sole = len(accounts) == 1 and str(accounts[0].id) == caller_id
            if not sole and len(accounts) > 1:
                logger.warning(
                    "Email claims refused: %d accounts share one email in different letter cases (user ids %s)",
                    len(accounts), ", ".join(str(u.id) for u in accounts),
                )
        except Exception:
            logger.warning("Could not check for case-duplicate accounts; no email claim holds.", exc_info=True)
            sole = False
    try:
        current_user[_SOLE_ACCOUNT_KEY] = {"scope": scope, "sole": sole}
    except TypeError:
        pass
    return sole


def is_guest_order_owner(order: typing.Any, current_user: typing.Optional[dict], *, sole_account: bool) -> bool:
    """Return True when `current_user` is the real owner of an unlinked guest order
    (`order.userId is None`) via case-insensitive email match within the account's claim window.
    `sole_account`: sole_account_for_email for this caller, worked out once per
    request by the route (this check runs per order row and makes no query).
    """
    if not current_user or not order or not sole_account:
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
