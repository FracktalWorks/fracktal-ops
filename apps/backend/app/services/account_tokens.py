"""
account_tokens.py — signed, emailed links (password reset, quote links).

No table: each link is a JWT with its own audience, so it is never accepted
as a login token and a login token is never accepted as a link. It carries
what it needs to be checked against the account as it is *now*:

- A password-reset link carries the keyed fingerprint of the password hash
  it was issued for (auth.password_fingerprint, the same `pwv` sessions
  carry). Resetting changes the hash, so the link works once, and an older
  link stops working as soon as the password changes any other way.
- A quote link names the quote and the address it was emailed to, not an
  account: the person may not have one yet. Opened while signed in to an
  account with that address, it lets the account claim the quote
  (quote_claims.py, POST /api/quotes/groups/{id}/claim).

auth.py imports this module inside its handlers, not at the top, so the
import below doesn't go round in a circle.
"""

import hmac
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple, Optional

import jwt

from app.api.routes.auth import ALGORITHM, SECRET_KEY, password_fingerprint
from app.services.customer_snapshot import normalize_customer_email


class AccountLinkToken:
    """One kind of emailed account link. Subclasses say what it's bound to."""

    audience: str = ""
    lifetime: timedelta = timedelta(hours=1)

    def claims_for(self, user: Any) -> dict:
        return {}

    def matches(self, user: Any, payload: dict) -> bool:
        return True

    def issue(self, user: Any, now: Optional[datetime] = None) -> str:
        now = now or datetime.now(timezone.utc)
        payload = {"sub": user.id, "aud": self.audience, "iat": now, "exp": now + self.lifetime}
        payload.update(self.claims_for(user))
        return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

    def user_id(self, token: str) -> Optional[str]:
        """The account the token names, if it's genuine, unexpired and of this kind."""
        payload = self._decode(token)
        return payload.get("sub") if payload else None

    def verify(self, token: str, user: Any) -> bool:
        payload = self._decode(token)
        return bool(payload) and payload.get("sub") == user.id and self.matches(user, payload)

    def _decode(self, token: str) -> Optional[dict]:
        try:
            return jwt.decode(
                token, SECRET_KEY, algorithms=[ALGORITHM], audience=self.audience,
                options={"require": ["exp", "aud", "sub"]},
            )
        except jwt.PyJWTError:
            return None


class PasswordResetToken(AccountLinkToken):
    audience = "password-reset"
    lifetime = timedelta(minutes=15)

    def claims_for(self, user: Any) -> dict:
        return {"pwf": password_fingerprint(user.passwordHash)}

    def matches(self, user: Any, payload: dict) -> bool:
        # An account with no password (a disabled staff account) never matches.
        if not getattr(user, "passwordHash", None):
            return False
        return hmac.compare_digest(str(payload.get("pwf", "")), password_fingerprint(user.passwordHash))


password_reset_tokens = PasswordResetToken()


class QuoteClaim(NamedTuple):
    quote_id: str
    email: str


class QuoteClaimToken(AccountLinkToken):
    """The `?claim=` code on a quote email's link (Metorite 1567).

    Bound to the quote (`sub`: the id in the link, a quote group or a line
    from before groups) and the address the email went to (`eml`, normalised
    like customer_snapshot.normalize_customer_email), never to an account, so
    the account-bound issue/verify don't apply.

    It lasts as long as the quote's price does: until the latest expiry on
    its lines, but at least MIN_LIFETIME (a link sent just before expiry
    still opens the quote, to read it or ask for a new one) and at most
    MAX_LIFETIME (a forwarded email stops working). With no expiry on any
    line, `lifetime`: 30 days, the validity pricing gives a quoted price
    (order_drafts.QUOTE_VALIDITY_DAYS)."""

    audience = "quote-claim"
    lifetime = timedelta(days=30)
    MIN_LIFETIME = timedelta(days=1)
    MAX_LIFETIME = timedelta(days=90)

    def issue(self, user: Any, now: Optional[datetime] = None) -> str:
        raise TypeError("A quote link is issued for a quote and an address: use issue_for_quote.")

    def verify(self, token: str, user: Any) -> bool:
        return False

    def lifetime_for(self, quote_expires_at: Optional[datetime], now: datetime) -> timedelta:
        if quote_expires_at is None:
            return self.lifetime
        if quote_expires_at.tzinfo is None:
            quote_expires_at = quote_expires_at.replace(tzinfo=timezone.utc)
        return min(max(quote_expires_at - now, self.MIN_LIFETIME), self.MAX_LIFETIME)

    def issue_for_quote(
        self,
        quote_id: str,
        email: str,
        *,
        quote_expires_at: Optional[datetime] = None,
        now: Optional[datetime] = None,
    ) -> str:
        address = normalize_customer_email(email)
        if not quote_id or not address:
            raise ValueError("A quote link needs the quote and the address it is sent to.")
        now = now or datetime.now(timezone.utc)
        payload = {
            "sub": str(quote_id),
            "eml": address,
            "aud": self.audience,
            "iat": now,
            "exp": now + self.lifetime_for(quote_expires_at, now),
        }
        return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

    def read(self, token: Any) -> Optional[QuoteClaim]:
        """The quote and address a genuine, unexpired quote link names, or None."""
        if not isinstance(token, str) or not token:
            return None
        payload = self._decode(token)
        if not payload:
            return None
        quote_id = payload.get("sub")
        address = normalize_customer_email(payload.get("eml"))
        if not isinstance(quote_id, str) or not quote_id or not address:
            return None
        return QuoteClaim(quote_id, address)


quote_claim_tokens = QuoteClaimToken()
