"""#527 step 4: two-factor login for staff.

An admin must enter a code from an authenticator app; internal staff may turn
it on; customers never see it. An admin without it set up gets a setup token
at login, good only for the two setup routes, and finishes setup on the login
page. These go through the real routes; only the users table is faked (with
Prisma's update/update_many semantics, so the one-use-per-code rule is
exercised for real).
"""

import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

import jwt  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import auth  # noqa: E402
from app.services import totp  # noqa: E402
from main import app  # noqa: E402

PASSWORD = "a-long-password-1"
HASH = auth.get_password_hash(PASSWORD)
ADMIN_ID = "11111111-1111-1111-1111-111111111111"
STAFF_ID = "22222222-2222-2222-2222-222222222222"
CUSTOMER_ID = "33333333-3333-3333-3333-333333333333"


def _user(uid, role, email, *, secret=None, enabled=False):
    return SimpleNamespace(
        id=uid, name=role.title(), email=email, phone=None, company=None, role=role,
        passwordHash=HASH, createdAt=datetime(2026, 1, 1),
        totpSecret=totp.encrypt_secret(secret) if secret else None,
        totpEnabledAt=datetime(2026, 12, 1) if enabled else None,
        totpLastStep=None, totpFailedCount=0, totpLockedUntil=None,
    )


class FakeUsers:
    """The users table, with the where-clauses auth.py uses."""

    def __init__(self, *users):
        self.rows = {u.id: u for u in users}

    def _get(self, where):
        if "id" in where:
            return self.rows.get(where["id"])
        return next((u for u in self.rows.values() if u.email == where.get("email")), None)

    async def find_unique(self, where):
        return self._get(where)

    async def find_many(self, where, take=None):
        wanted = where["email"]["equals"].lower()  # login: any letter case
        found = [u for u in self.rows.values() if u.email.lower() == wanted]
        return found[:take] if take else found

    async def update(self, where, data):
        user = self._get(where)
        for k, v in data.items():
            if isinstance(v, dict) and "increment" in v:
                v = (getattr(user, k) or 0) + v["increment"]
            setattr(user, k, v)
        return user

    async def update_many(self, where, data):
        user = self.rows.get(where.get("id"))
        if user is None:
            return 0
        if "totpEnabledAt" in where and where["totpEnabledAt"] is None and user.totpEnabledAt is not None:
            return 0
        if "OR" in where:
            def holds(cond):
                last = cond["totpLastStep"]
                if last is None:
                    return user.totpLastStep is None
                return user.totpLastStep is not None and user.totpLastStep < last["lt"]
            if not any(holds(c) for c in where["OR"]):
                return 0
        for k, v in data.items():
            setattr(user, k, v)
        return 1


def _db(*users):
    db = MagicMock()
    db.user = FakeUsers(*users)
    db.activitylog.create = AsyncMock()
    return db


async def _call(db, method, path, *, token=None, json=None):
    auth._login_attempts.clear()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with patch("app.api.routes.auth.db", db):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            return await c.request(method, path, headers=headers, json=json)


async def _login(db, email, code=None):
    body = {"email": email, "password": PASSWORD}
    if code is not None:
        body["totpCode"] = code
    return await _call(db, "POST", "/api/auth/login", json=body)


def _now_code(secret):
    return totp.code_at(secret, totp.current_step())


def _detail(r):
    return r.json()["detail"]


class AdminWithTwoFactor(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.secret = totp.generate_secret()
        self.db = _db(_user(ADMIN_ID, "admin", "admin@example.com", secret=self.secret, enabled=True))

    async def test_the_password_alone_asks_for_the_code(self):
        r = await _login(self.db, "admin@example.com")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(_detail(r)["code"], "totp_required")
        self.assertNotIn("access_token", r.json())

    async def test_a_wrong_code_is_refused(self):
        wrong = str((int(_now_code(self.secret)) + 1) % 1_000_000).zfill(6)
        r = await _login(self.db, "admin@example.com", wrong)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(_detail(r)["code"], "totp_invalid")

    async def test_the_right_code_signs_in_and_cannot_be_used_twice(self):
        code = _now_code(self.secret)
        r = await _login(self.db, "admin@example.com", code)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["user"]["role"], "admin")
        again = await _login(self.db, "admin@example.com", code)
        self.assertEqual(again.status_code, 401)
        self.assertEqual(_detail(again)["code"], "totp_invalid")

    async def test_a_wrong_password_never_mentions_the_code(self):
        r = await _call(self.db, "POST", "/api/auth/login", json={"email": "admin@example.com", "password": "nope-nope-1"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(_detail(r), "Invalid email or password")

    async def test_the_requirement_switch_never_skips_a_code_already_set_up(self):
        with patch.object(auth, "ADMIN_TOTP_REQUIRED", False):
            r = await _login(self.db, "admin@example.com")
        self.assertEqual(_detail(r)["code"], "totp_required")

    async def test_an_unreadable_secret_is_cleared_and_set_up_again(self):
        # The key changed: nobody could ever pass, so the admin re-enrolls.
        self.db.user.rows[ADMIN_ID].totpSecret = "garbage"
        r = await _login(self.db, "admin@example.com", "123456")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(_detail(r)["code"], "totp_setup_required")
        admin = self.db.user.rows[ADMIN_ID]
        self.assertIsNone(admin.totpSecret)
        self.assertIsNone(admin.totpEnabledAt)
        self.assertEqual(self.db.activitylog.create.await_args.kwargs["data"]["action"], "totp_cleared_unreadable")

    async def test_five_wrong_codes_lock_the_account_even_for_the_right_code(self):
        good = _now_code(self.secret)
        wrong = str((int(good) + 500_000) % 1_000_000).zfill(6)
        for _ in range(auth.TOTP_FAILURES_PER_LOCK):
            r = await _login(self.db, "admin@example.com", wrong)
            self.assertEqual(_detail(r)["code"], "totp_invalid")
        admin = self.db.user.rows[ADMIN_ID]
        self.assertEqual(admin.totpFailedCount, auth.TOTP_FAILURES_PER_LOCK)
        self.assertIsNotNone(admin.totpLockedUntil)
        locked = await _login(self.db, "admin@example.com", good)
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(_detail(locked)["code"], "totp_locked")
        self.assertIn("15 minutes", _detail(locked)["message"])

    async def test_a_right_code_after_the_lock_ends_clears_the_count(self):
        admin = self.db.user.rows[ADMIN_ID]
        admin.totpFailedCount = 7
        r = await _login(self.db, "admin@example.com", _now_code(self.secret))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(admin.totpFailedCount, 0)
        self.assertIsNone(admin.totpLockedUntil)

    def test_each_further_lock_lasts_twice_as_long_up_to_a_day(self):
        self.assertEqual([auth.totp_lock_minutes(n) for n in (5, 10, 15, 20)], [15, 30, 60, 120])
        self.assertEqual(auth.totp_lock_minutes(500), 24 * 60)


class AdminSetup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = _db(_user(ADMIN_ID, "admin", "admin@example.com"))

    async def _setup_token(self):
        r = await _login(self.db, "admin@example.com")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(_detail(r)["code"], "totp_setup_required")
        return _detail(r)["setupToken"]

    async def test_an_admin_without_it_must_set_it_up(self):
        token = await self._setup_token()
        claims = jwt.decode(token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
        self.assertEqual(claims["purpose"], auth.TOTP_SETUP_PURPOSE)
        self.assertEqual(claims["exp"] - claims["iat"], auth.TOTP_SETUP_TOKEN_MINUTES * 60)

    async def test_the_setup_token_is_not_a_session(self):
        token = await self._setup_token()
        for path in ("/api/auth/me", "/api/internal/app-settings/"):
            with self.subTest(path=path):
                r = await _call(self.db, "GET", path, token=token)
                self.assertEqual(r.status_code, 401, r.text)
                self.assertEqual(_detail(r), "Finish setting up two-factor login first.")

    async def test_setup_then_a_code_turns_it_on_and_signs_in(self):
        token = await self._setup_token()
        r = await _call(self.db, "POST", "/api/auth/totp/setup", token=token)
        self.assertEqual(r.status_code, 200, r.text)
        secret = r.json()["secret"]
        self.assertIn(secret, r.json()["otpauthUri"])
        stored = self.db.user.rows[ADMIN_ID].totpSecret
        self.assertNotIn(secret, stored)  # encrypted at rest

        bad = await _call(self.db, "POST", "/api/auth/totp/enable", token=token, json={"code": "000000" if _now_code(secret) != "000000" else "111111"})
        self.assertEqual(bad.status_code, 400)
        self.assertIsNone(self.db.user.rows[ADMIN_ID].totpEnabledAt)

        code = _now_code(secret)
        ok = await _call(self.db, "POST", "/api/auth/totp/enable", token=token, json={"code": code})
        self.assertEqual(ok.status_code, 200, ok.text)
        session = ok.json()["access_token"]
        self.assertNotIn("purpose", jwt.decode(session, auth.SECRET_KEY, algorithms=[auth.ALGORITHM]))
        me = await _call(self.db, "GET", "/api/auth/me", token=session)
        self.assertEqual(me.status_code, 200, me.text)
        self.db.activitylog.create.assert_awaited()

        # The setup code is spent; the next login needs a newer one.
        again = await _login(self.db, "admin@example.com", code)
        self.assertEqual(_detail(again)["code"], "totp_invalid")
        # And setting it up again is refused while it's on.
        twice = await _call(self.db, "POST", "/api/auth/totp/setup", token=session, json={"password": PASSWORD})
        self.assertEqual(twice.status_code, 409)

    async def test_the_switch_off_lets_an_admin_in_without_it(self):
        with patch.object(auth, "ADMIN_TOTP_REQUIRED", False):
            r = await _login(self.db, "admin@example.com")
        self.assertEqual(r.status_code, 200, r.text)


class OtherRoles(unittest.IsolatedAsyncioTestCase):
    async def test_internal_staff_sign_in_without_it_and_may_turn_it_on(self):
        db = _db(_user(STAFF_ID, "internal", "staff@example.com"))
        r = await _login(db, "staff@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        setup = await _call(db, "POST", "/api/auth/totp/setup", token=r.json()["access_token"],
                            json={"password": PASSWORD})
        self.assertEqual(setup.status_code, 200, setup.text)

    async def test_a_normal_session_needs_the_password_to_set_it_up(self):
        # A stolen session must not be able to put the attacker's phone on the account.
        db = _db(_user(STAFF_ID, "internal", "staff@example.com"))
        token = (await _login(db, "staff@example.com")).json()["access_token"]
        for body in (None, {"password": "wrong-password-9"}):
            with self.subTest(body=body):
                r = await _call(db, "POST", "/api/auth/totp/setup", token=token, json=body)
                self.assertEqual(r.status_code, 401, r.text)
        self.assertIsNone(db.user.rows[STAFF_ID].totpSecret)

    async def test_customers_never_get_a_second_factor(self):
        db = _db(_user(CUSTOMER_ID, "customer", "c@example.com"))
        r = await _login(db, "c@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        setup = await _call(db, "POST", "/api/auth/totp/setup", token=r.json()["access_token"])
        self.assertEqual(setup.status_code, 403)


class Reset(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.admin_secret = totp.generate_secret()
        self.admin = _user(ADMIN_ID, "admin", "admin@example.com", secret=self.admin_secret, enabled=True)
        self.staff = _user(STAFF_ID, "internal", "staff@example.com", secret=totp.generate_secret(), enabled=True)
        self.customer = _user(CUSTOMER_ID, "customer", "c@example.com")
        self.db = _db(self.admin, self.staff, self.customer)

    async def _admin_session(self):
        r = await _login(self.db, "admin@example.com", _now_code(self.admin_secret))
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["access_token"]

    async def test_an_admin_resets_a_teammate_who_lost_their_phone(self):
        token = await self._admin_session()
        r = await _call(self.db, "POST", f"/api/auth/staff/{STAFF_ID}/totp/reset", token=token)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(self.staff.totpSecret)
        self.assertIsNone(self.staff.totpEnabledAt)
        self.assertEqual(self.db.activitylog.create.await_args.kwargs["data"]["action"], "totp_reset")
        # Internal staff then sign in with the password alone.
        self.assertEqual((await _login(self.db, "staff@example.com")).status_code, 200)

    async def test_only_admins_reset_and_only_staff_accounts(self):
        token = await self._admin_session()
        for target in (CUSTOMER_ID, "not-a-uuid", "44444444-4444-4444-4444-444444444444"):
            with self.subTest(target=target):
                r = await _call(self.db, "POST", f"/api/auth/staff/{target}/totp/reset", token=token)
                self.assertEqual(r.status_code, 404, r.text)
        self.staff.totpSecret, self.staff.totpEnabledAt = None, None
        staff_token = (await _login(self.db, "staff@example.com")).json()["access_token"]
        r = await _call(self.db, "POST", f"/api/auth/staff/{ADMIN_ID}/totp/reset", token=staff_token)
        self.assertEqual(r.status_code, 403)
        self.assertIsNotNone(self.admin.totpEnabledAt)


if __name__ == "__main__":
    unittest.main()
