"""
account_tokens.py — signed links for password reset and email verification.

No table: each link is a JWT with its own audience (so it's never accepted as
a login, project or resume token, and vice versa) that carries what it needs
to be checked against the account as it is *now*:

- A password-reset link carries a fingerprint of the password hash it was
  issued for. Resetting changes the hash, so the link stops working after one
  use, and an old link stops working once the password is changed any other
  way.
- A verification link carries the email it was sent to. If the account's
  email has changed since, the link no longer verifies anything.
"""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt

from app.api.routes.auth import ALGORITHM, SECRET_KEY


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
            return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], audience=self.audience)
        except jwt.PyJWTError:
            return None


def _password_fingerprint(password_hash: Optional[str]) -> str:
    return hashlib.sha256((password_hash or "").encode()).hexdigest()[:16]


class PasswordResetToken(AccountLinkToken):
    audience = "password-reset"
    lifetime = timedelta(hours=1)

    def claims_for(self, user: Any) -> dict:
        return {"pwf": _password_fingerprint(user.passwordHash)}

    def matches(self, user: Any, payload: dict) -> bool:
        return hmac.compare_digest(str(payload.get("pwf", "")), _password_fingerprint(user.passwordHash))


class EmailVerificationToken(AccountLinkToken):
    audience = "email-verify"
    lifetime = timedelta(days=3)

    def claims_for(self, user: Any) -> dict:
        return {"email": (user.email or "").strip().lower()}

    def matches(self, user: Any, payload: dict) -> bool:
        return payload.get("email") == (user.email or "").strip().lower()


password_reset_tokens = PasswordResetToken()
email_verification_tokens = EmailVerificationToken()
