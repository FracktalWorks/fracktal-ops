"""quote_claims.py — a quote email's link proves the inbox (Metorite 1567).

An email match counts only for records made after the account
(email_claims.py), because registering doesn't prove the address is yours.
That left a person staff quoted before they had an account unable to accept
it: they register with the address the quote went to, and the quote, being
older, is refused.

The email's link carries a signed code naming the quote and the address it
went to (account_tokens.QuoteClaimToken). Opening it while signed in to an
account with that address is proof the account reads that inbox, so
POST /api/quotes/groups/{id}/claim records a claim: one `quote_claimed`
activity row per quote line, with the account as its user. The owner checks
(quotes._assert_quote_owner, customer.list_my_quotes) accept an email match
on a claimed quote as they accept one inside the window. The row is the
durable record and the audit trail at once, and needs no schema change. It
never holds the code.

A claim never replaces the email match, only the window: the account's
address must still be the quote's. It never touches a quote bound to an
account (an order or project with a userId).
"""

import logging
import typing
from datetime import datetime, timezone
from urllib.parse import quote as url_quote

from app.services.account_tokens import quote_claim_tokens

logger = logging.getLogger("uvicorn")

QUOTE_CLAIMED_ACTION = "quote_claimed"


def _aware(value: typing.Any) -> typing.Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def quote_expires_at(lines: typing.Iterable[typing.Any]) -> typing.Optional[datetime]:
    """The latest expiry on the quote's lines, or None if none has one."""
    expiries = [e for e in (_aware(getattr(line, "expiresAt", None)) for line in lines) if e]
    return max(expiries) if expiries else None


def quote_link(frontend_url: str, quote_id: str, email: str, lines: typing.Iterable[typing.Any]) -> str:
    """The quote page's address for an email to `email`, with its claim code."""
    base = f"{frontend_url}/quote/{quote_id}"
    try:
        token = quote_claim_tokens.issue_for_quote(quote_id, email, quote_expires_at=quote_expires_at(lines))
    except ValueError:
        return base
    return f"{base}?claim={url_quote(token, safe='')}"


def _claim_where(item: typing.Any, user_id: str) -> dict:
    where: dict = {"action": QUOTE_CLAIMED_ACTION, "userId": user_id}
    group_id = getattr(item, "quoteGroupId", None)
    if group_id:
        # A claim covers the whole quote: a line staff add to the group later
        # is part of the quote the account proved it was sent.
        where["OR"] = [{"quoteLineId": item.id}, {"quoteLine": {"is": {"quoteGroupId": group_id}}}]
    else:
        where["quoteLineId"] = item.id
    return where


async def claimed_through_link(db: typing.Any, item: typing.Any, user_id: typing.Optional[str]) -> bool:
    """Whether `user_id` claimed this quote line's quote through its email link.

    Fails closed: if the activity table can't be read, there is no claim."""
    if not user_id or not getattr(item, "id", None):
        return False
    try:
        row = await db.activitylog.find_first(where=_claim_where(item, str(user_id)))
    except Exception:
        logger.warning("Could not read quote claims; treating the quote as unclaimed.", exc_info=True)
        return False
    return row is not None


async def claimed_scope(db: typing.Any, user_id: typing.Optional[str]) -> typing.Optional[dict]:
    """A QuoteLineItem filter for the lines of every quote `user_id` claimed,
    or None if it claimed none (or claims can't be read)."""
    if not user_id:
        return None
    try:
        rows = await db.activitylog.find_many(
            where={"action": QUOTE_CLAIMED_ACTION, "userId": str(user_id), "quoteLineId": {"not": None}},
            include={"quoteLine": True},
        )
    except Exception:
        logger.warning("Could not read quote claims for My quotes.", exc_info=True)
        return None
    line_ids = sorted({r.quoteLineId for r in rows if getattr(r, "quoteLineId", None)})
    group_ids = sorted({
        r.quoteLine.quoteGroupId for r in rows
        if getattr(r, "quoteLine", None) is not None and getattr(r.quoteLine, "quoteGroupId", None)
    })
    if not line_ids and not group_ids:
        return None
    scope: typing.List[dict] = []
    if line_ids:
        scope.append({"id": {"in": line_ids}})
    if group_ids:
        scope.append({"quoteGroupId": {"in": group_ids}})
    return {"OR": scope}
