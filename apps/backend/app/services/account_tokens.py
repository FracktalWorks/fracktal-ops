"""
account_tokens.py — signed, emailed account links (password reset).

No table: each link is a JWT with its own audience, so it is never accepted
as a login token and a login token is never accepted as a link. It carries
what it needs to be checked against the account as it is *now*:

- A password-reset link carries the keyed fingerprint of the password hash
  it was issued for (auth.password_fingerprint, the same `pwv` sessions
  carry). Resetting changes the hash, so the link works once, and an older
  link stops working as soon as the password changes any other way.

auth.py imports this module inside its handlers, not at the top, so the
import below doesn't go round in a circle.
"""

import hmac
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt

from app.api.routes.auth import ALGORITHM, SECRET_KEY, password_fingerprint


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
