"""
#527 step 3: staff sessions are short.

Admin and internal tokens can change every price, margin and machine rate, and
nothing revokes a token before it expires, so staff tokens last
STAFF_ACCESS_TOKEN_EXPIRE_MINUTES (12 h) while customers keep 7 days. The limit
is enforced in get_current_user by the user's role *now*, so a token minted
before a promotion to staff, or a 7-day staff token minted before this change,
stops working once it is older than the staff limit.

These go through the real routes (POST /login, GET /me); only the database is
mocked.
"""

import os
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

import jwt  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import auth  # noqa: E402
from main import app  # noqa: E402

STAFF_LIMIT = timedelta(minutes=auth.STAFF_ACCESS_TOKEN_EXPIRE_MINUTES)
CUSTOMER_LIMIT = timedelta(minutes=auth.ACCESS_TOKEN_EXPIRE_MINUTES)


def _user(role, password_hash=None, email="someone@example.com"):
    return SimpleNamespace(
        id="user-1", name="Someone", email=email, phone=None, company=None,
        role=role, passwordHash=password_hash, createdAt=datetime(2026, 1, 1),
    )


def _db_returning(user):
    db = MagicMock()
    db.user.find_unique = AsyncMock(return_value=user)
    db.user.find_many = AsyncMock(return_value=[user] if user else [])
    return db


def _token(*, issued_ago=None, lifetime, legacy=False, role="admin"):
    """A token issued `issued_ago` before now. legacy=True leaves out `iat`,
    as every token minted before this change did."""
    now = datetime.utcnow()
    issued = now - (issued_ago or timedelta(0))
    payload = {"sub": "user-1", "role": role, "exp": issued + lifetime}
    if not legacy:
        payload["iat"] = issued
    return jwt.encode(payload, auth.SECRET_KEY, algorithm=auth.ALGORITHM)


class Lifetimes(unittest.TestCase):
    def test_staff_get_twelve_hours_and_customers_a_week(self):
        self.assertEqual(auth.STAFF_ACCESS_TOKEN_EXPIRE_MINUTES, 12 * 60)
        self.assertEqual(auth.access_token_lifetime("admin"), STAFF_LIMIT)
        self.assertEqual(auth.access_token_lifetime("internal"), STAFF_LIMIT)
        self.assertEqual(auth.access_token_lifetime("customer"), CUSTOMER_LIMIT)
        self.assertEqual(auth.access_token_lifetime(None), CUSTOMER_LIMIT)

    def test_new_tokens_carry_issued_at(self):
        token = auth.create_access_token({"sub": "u"}, expires_delta=timedelta(hours=1))
        payload = jwt.decode(token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
        self.assertIn("iat", payload)
        self.assertEqual(payload["exp"] - payload["iat"], 3600)

    def test_legacy_token_issue_time_is_exp_minus_a_week(self):
        exp = datetime(2026, 12, 8, 10, 0, 0)  # naive UTC
        exp_epoch = int((exp - datetime(1970, 1, 1)).total_seconds())
        self.assertEqual(auth.token_issued_at({"exp": exp_epoch}), exp - CUSTOMER_LIMIT)
        self.assertIsNone(auth.token_issued_at({}))


class LoginMintsByRole(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def _login_lifetime(self, role, email):
        user = _user(role, auth.get_password_hash("a-long-password"), email=email)
        # Two-factor login has its own tests (test_totp_login.py).
        with patch("app.api.routes.auth.db", _db_returning(user)), patch.object(auth, "ADMIN_TOTP_REQUIRED", False):
            res = await self.client.post("/api/auth/login", json={"email": email, "password": "a-long-password"})
        self.assertEqual(res.status_code, 200, res.text)
        payload = jwt.decode(res.json()["access_token"], auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
        return payload["exp"] - payload["iat"]

    async def test_admin_login_lasts_twelve_hours(self):
        self.assertEqual(await self._login_lifetime("admin", "admin-527@example.com"), STAFF_LIMIT.total_seconds())

    async def test_internal_login_lasts_twelve_hours(self):
        self.assertEqual(await self._login_lifetime("internal", "internal-527@example.com"), STAFF_LIMIT.total_seconds())

    async def test_customer_login_still_lasts_a_week(self):
        self.assertEqual(await self._login_lifetime("customer", "customer-527@example.com"), CUSTOMER_LIMIT.total_seconds())


class StaffLimitEnforcedOnEveryRequest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")

    async def asyncTearDown(self):
        await self.client.aclose()

    async def _me(self, token, role, password_hash="$2b$12$an-active-account-hash"):
        with patch("app.api.routes.auth.db", _db_returning(_user(role, password_hash=password_hash))):
            return await self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})

    async def test_fresh_staff_token_works(self):
        res = await self._me(_token(issued_ago=timedelta(hours=1), lifetime=STAFF_LIMIT), "admin")
        self.assertEqual(res.status_code, 200, res.text)

    async def test_legacy_seven_day_staff_token_older_than_twelve_hours_is_refused(self):
        # Minted before this change: 7-day lifetime, no iat, issued 2 days ago.
        token = _token(issued_ago=timedelta(days=2), lifetime=CUSTOMER_LIMIT, legacy=True)
        res = await self._me(token, "admin")
        self.assertEqual(res.status_code, 401, res.text)

    async def test_legacy_seven_day_staff_token_younger_than_twelve_hours_still_works(self):
        token = _token(issued_ago=timedelta(hours=3), lifetime=CUSTOMER_LIMIT, legacy=True)
        res = await self._me(token, "internal")
        self.assertEqual(res.status_code, 200, res.text)

    async def test_customer_token_promoted_to_admin_is_held_to_the_staff_limit(self):
        # Issued as a customer 2 days ago (7-day exp), the user is admin now.
        token = _token(issued_ago=timedelta(days=2), lifetime=CUSTOMER_LIMIT, role="customer")
        res = await self._me(token, "admin")
        self.assertEqual(res.status_code, 401, res.text)

    async def test_customer_token_two_days_old_still_works(self):
        token = _token(issued_ago=timedelta(days=2), lifetime=CUSTOMER_LIMIT, role="customer")
        res = await self._me(token, "customer")
        self.assertEqual(res.status_code, 200, res.text)


class LockedStaffAccount(StaffLimitEnforcedOnEveryRequest):
    """#527 step 2 (no schema change): clearing a staff user's password locks
    them out now, not when their token expires. Login already refuses a user
    with no password; their live sessions must stop too."""

    async def test_a_staff_token_stops_working_once_the_password_is_cleared(self):
        for role in ("admin", "internal"):
            with self.subTest(role=role):
                token = _token(issued_ago=timedelta(minutes=5), lifetime=STAFF_LIMIT, role=role)
                res = await self._me(token, role, password_hash=None)
                self.assertEqual(res.status_code, 401, res.text)
                self.assertIn("disabled", res.json()["detail"])

    async def test_a_customer_without_a_password_is_not_affected(self):
        # Out of #527's scope: staff accounts only.
        token = _token(issued_ago=timedelta(hours=1), lifetime=CUSTOMER_LIMIT, role="customer")
        res = await self._me(token, "customer", password_hash=None)
        self.assertEqual(res.status_code, 200, res.text)


if __name__ == "__main__":
    unittest.main()
