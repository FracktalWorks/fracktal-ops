"""Sign-in audit trail (Metorite 1574).

Every sign-in path writes login_succeeded, every refusal login_failed with a
reason, and POST /api/auth/logout writes logout. No row holds a password,
token, code or an unknown typed email; the answers don't change; a failing
log never breaks signing in; and the address recorded follows the
trusted-proxy rule (#426). Real routes; only the users and activity_logs
tables are faked.
"""

import asyncio
import json
import logging
import os
import pathlib
import re
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient  # noqa: E402
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware  # noqa: E402

from app.api.routes import auth  # noqa: E402
from app.services import totp  # noqa: E402
from main import app  # noqa: E402

PASSWORD = "a-long-password-1"
HASH = auth.get_password_hash(PASSWORD)
CUSTOMER_ID = "33333333-3333-3333-3333-333333333333"
STAFF_ID = "22222222-2222-2222-2222-222222222222"
ADMIN_ID = "11111111-1111-1111-1111-111111111111"
UNKNOWN_EMAIL = "Nobody.Here@Example.com"
LONG_AGENT = "Mozilla/5.0 " + "x" * 400

# The real trusted range, from the Dockerfile's CMD line (as test_client_ip.py).
_CMD = next(l for l in pathlib.Path(__file__).with_name("Dockerfile").read_text().splitlines() if l.startswith("CMD "))
TRUSTED = re.search(r"--forwarded-allow-ips=(\S+)", _CMD).group(1)


def _user(uid, role, email, *, secret=None, enabled=False, password_hash=HASH):
    return SimpleNamespace(
        id=uid, name=role.title(), email=email, phone=None, company=None, role=role,
        passwordHash=password_hash, createdAt=datetime(2026, 1, 1),
        totpSecret=totp.encrypt_secret(secret) if secret else None,
        totpEnabledAt=datetime(2026, 12, 1) if enabled else None,
        totpLastStep=None, totpFailedCount=0, totpLockedUntil=None,
    )


class FakeUsers:
    def __init__(self, *users):
        self.rows = {u.id: u for u in users}

    def _get(self, where):
        if "id" in where:
            return self.rows.get(where["id"])
        return next((u for u in self.rows.values() if u.email == where.get("email")), None)

    async def find_unique(self, where):
        return self._get(where)

    async def find_many(self, where, take=None):
        # Login's any-letter-case lookup (#683): Prisma's insensitive filter,
        # with the LIKE escapes email_match_filter adds taken off again.
        wanted = where["email"]["equals"].replace("\\%", "%").replace("\\_", "_").lower()
        found = [u for u in self.rows.values() if (u.email or "").lower() == wanted]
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

    async def create(self, data):
        user = _user("44444444-4444-4444-4444-444444444444", data["role"], data["email"],
                     password_hash=data["passwordHash"])
        self.rows[user.id] = user
        return user


def _db(*users):
    db = MagicMock()
    db.user = FakeUsers(*users)
    db.activitylog.create = AsyncMock()
    return db


def _reset_limits():
    auth._login_attempts.clear()
    auth._capped_attempts.clear()
    auth._sign_in_limits.clear()


async def _call(db, method, path, *, token=None, json_body=None, headers=None, asgi=None, client=("127.0.0.1", 123)):
    h = {"User-Agent": LONG_AGENT}
    if token:
        h["Authorization"] = f"Bearer {token}"
    h.update(headers or {})
    with patch("app.api.routes.auth.db", db):
        transport = ASGITransport(app=asgi or app, client=client)
        async with AsyncClient(transport=transport, base_url="http://t") as c:
            return await c.request(method, path, headers=h, json=json_body)


async def _login(db, email, password=PASSWORD, code=None, **kw):
    body = {"email": email, "password": password}
    if code is not None:
        body["totpCode"] = code
    return await _call(db, "POST", "/api/auth/login", json_body=body, **kw)


def _rows(db):
    out = []
    for call in db.activitylog.create.await_args_list:
        data = dict(call.kwargs["data"])
        details = data.get("details")
        data["details"] = getattr(details, "data", details)
        out.append(data)
    return out


def _sign_in_rows(db):
    return [r for r in _rows(db) if r["action"] in (
        "login_succeeded", "login_failed", "login_second_factor_requested", "logout")]


def _code(secret):
    return totp.code_at(secret, totp.current_step())


def _wrong(secret):
    return str((int(_code(secret)) + 500_000) % 1_000_000).zfill(6)


def _staff_token(uid, role):
    return auth.issue_access_token(uid, role, HASH)


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        _reset_limits()
        self.secret = totp.generate_secret()
        self.customer = _user(CUSTOMER_ID, "customer", "cust@example.com")
        self.staff = _user(STAFF_ID, "internal", "staff@example.com")
        self.admin = _user(ADMIN_ID, "admin", "admin@example.com", secret=self.secret, enabled=True)
        self.db = _db(self.customer, self.staff, self.admin)

    def assert_one(self, action, **fields):
        rows = [r for r in _sign_in_rows(self.db) if r["action"] == action]
        self.assertEqual(len(rows), 1, _sign_in_rows(self.db))
        row = rows[0]
        for k, v in fields.items():
            self.assertEqual(row["details"].get(k) if k != "userId" else row["userId"], v, (k, row))
        return row


class Logout(Base):
    async def test_a_signed_in_customer_leaves_one_logout_row(self):
        token = auth.issue_access_token(CUSTOMER_ID, "customer", HASH)
        r = await _call(self.db, "POST", "/api/auth/logout", token=token)
        self.assertEqual(r.status_code, 204)
        self.assertEqual(r.content, b"")
        row = self.assert_one("logout", userId=CUSTOMER_ID, role="customer", accountKind="customer", ip="127.0.0.1")
        self.assertEqual(len(row["details"]["userAgent"]), auth.USER_AGENT_MAX_CHARS)
        self.assertTrue(LONG_AGENT.startswith(row["details"]["userAgent"]))
        self.assertEqual(len(_rows(self.db)), 1)

    async def test_staff_sign_out_is_recorded_as_staff(self):
        r = await _call(self.db, "POST", "/api/auth/logout", token=_staff_token(STAFF_ID, "internal"))
        self.assertEqual(r.status_code, 204)
        self.assert_one("logout", userId=STAFF_ID, role="internal", accountKind="staff", ip="127.0.0.1")

    async def test_no_token_or_a_bad_one_is_204_and_records_nothing(self):
        setup_only = auth.issue_access_token(ADMIN_ID, "admin", HASH, purpose=auth.TOTP_SETUP_PURPOSE)
        stale = auth.issue_access_token(CUSTOMER_ID, "customer", auth.get_password_hash("an-old-password"))
        for name, token in (("none", None), ("garbage", "not.a.jwt"), ("setup token", setup_only),
                            ("password since changed", stale)):
            with self.subTest(token=name):
                r = await _call(self.db, "POST", "/api/auth/logout", token=token)
                self.assertEqual(r.status_code, 204)
                self.assertEqual(r.content, b"")
        self.db.activitylog.create.assert_not_awaited()

    async def test_logout_is_rate_limited_per_address(self):
        token = auth.issue_access_token(CUSTOMER_ID, "customer", HASH)
        for _ in range(auth.LOGOUT_PER_IP_PER_MINUTE):
            self.assertEqual((await _call(self.db, "POST", "/api/auth/logout", token=token)).status_code, 204)
        r = await _call(self.db, "POST", "/api/auth/logout", token=token)
        self.assertEqual(r.status_code, 429)
        self.assertEqual(self.db.activitylog.create.await_count, auth.LOGOUT_PER_IP_PER_MINUTE)


class SignedIn(Base):
    async def test_customer_password_login(self):
        r = await _login(self.db, "cust@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        self.assert_one("login_succeeded", userId=CUSTOMER_ID, role="customer", accountKind="customer",
                        method="password", twoFactor=False, ip="127.0.0.1")

    async def test_staff_password_login_without_two_factor(self):
        r = await _login(self.db, "staff@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        self.assert_one("login_succeeded", userId=STAFF_ID, role="internal", accountKind="staff",
                        method="password", twoFactor=False)

    async def test_the_two_factor_step(self):
        first = await _login(self.db, "admin@example.com")
        self.assertEqual(first.status_code, 401)
        r = await _login(self.db, "admin@example.com", code=_code(self.secret))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([x["action"] for x in _sign_in_rows(self.db)],
                         ["login_second_factor_requested", "login_succeeded"])
        self.assert_one("login_succeeded", userId=ADMIN_ID, role="admin", accountKind="staff",
                        method="password", twoFactor=True)

    async def test_turning_two_factor_on_signs_in(self):
        admin = _user(ADMIN_ID, "admin", "new-admin@example.com")
        self.db = _db(admin)
        r = await _login(self.db, "new-admin@example.com")
        setup_token = r.json()["detail"]["setupToken"]
        self.assertEqual(_sign_in_rows(self.db), [], "setting up is a step, not a refusal")
        setup = await _call(self.db, "POST", "/api/auth/totp/setup", token=setup_token)
        secret = setup.json()["secret"]
        r = await _call(self.db, "POST", "/api/auth/totp/enable", token=setup_token,
                        json_body={"code": _code(secret)})
        self.assertEqual(r.status_code, 200, r.text)
        self.assert_one("login_succeeded", userId=ADMIN_ID, role="admin", method="totp_setup", twoFactor=True)

    async def test_registering_signs_in(self):
        r = await _call(self.db, "POST", "/api/auth/register", json_body={
            "name": "New", "email": "new@example.com", "password": PASSWORD, "confirm_password": PASSWORD,
        })
        self.assertEqual(r.status_code, 201, r.text)
        row = self.assert_one("login_succeeded", role="customer", accountKind="customer", method="register",
                              twoFactor=False)
        self.assertEqual(row["userId"], r.json()["user"]["id"])


class Refused(Base):
    async def _fails(self, reason, response, user_id):
        row = self.assert_one("login_failed", reason=reason, ip="127.0.0.1", userId=user_id)
        self.assertIn(reason, auth.LOGIN_FAILURE_REASONS)
        self.assertLessEqual(len(row["details"]["userAgent"]), auth.USER_AGENT_MAX_CHARS)
        self.assertNotIn("access_token", response.text)
        return row

    async def test_no_account(self):
        r = await _login(self.db, UNKNOWN_EMAIL)
        self.assertEqual(r.status_code, 401)
        row = await self._fails("no_account", r, None)
        self.assertEqual(row["details"]["emailHash"], auth.sign_in_email_hash(UNKNOWN_EMAIL))
        # One address, however it was typed, groups together.
        self.assertEqual(auth.sign_in_email_hash(" nobody.here@example.COM "), auth.sign_in_email_hash(UNKNOWN_EMAIL))
        self.assertNotIn("role", row["details"])

    async def test_wrong_password(self):
        r = await _login(self.db, "cust@example.com", password="not-the-password")
        self.assertEqual(r.status_code, 401)
        row = await self._fails("wrong_password", r, CUSTOMER_ID)
        self.assertNotIn("emailHash", row["details"])

    async def test_disabled_account(self):
        self.staff.passwordHash = None
        r = await _login(self.db, "staff@example.com")
        self.assertEqual(r.status_code, 401)
        await self._fails("disabled", r, STAFF_ID)

    async def test_a_customer_with_no_password_is_not_called_disabled(self):
        self.customer.passwordHash = None
        r = await _login(self.db, "cust@example.com")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json(), {"detail": "Invalid email or password"})
        await self._fails("no_password", r, CUSTOMER_ID)

    async def test_rate_limited_is_recorded_once_per_minute(self):
        for _ in range(auth._LOGIN_MAX_ATTEMPTS):
            await _login(self.db, "cust@example.com", password="wrong-one")
        for _ in range(3):
            r = await _login(self.db, "cust@example.com", password="wrong-one")
            self.assertEqual(r.status_code, 429)
        rows = [x for x in _sign_in_rows(self.db) if x["details"]["reason"] == "rate_limited"]
        self.assertEqual(len(rows), 1, "a flood is one row, not one per refused try")
        self.assertIsNone(rows[0]["userId"])
        self.assertEqual(rows[0]["details"]["emailHash"], auth.sign_in_email_hash("cust@example.com"))

    async def test_code_missing_is_a_step_not_a_failure(self):
        # Every admin sign-in starts without the code: not a login_failed.
        r = await _login(self.db, "admin@example.com")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["detail"]["code"], "totp_required")
        row = self.assert_one("login_second_factor_requested", userId=ADMIN_ID, role="admin",
                              accountKind="staff", ip="127.0.0.1")
        self.assertNotIn("reason", row["details"])
        self.assertEqual([x for x in _sign_in_rows(self.db) if x["action"] == "login_failed"], [])
        self.assertNotIn("totp_required", auth.LOGIN_FAILURE_REASONS)

    async def test_code_wrong(self):
        r = await _login(self.db, "admin@example.com", code=_wrong(self.secret))
        self.assertEqual(r.status_code, 401)
        await self._fails("totp_invalid", r, ADMIN_ID)

    async def test_locked_after_wrong_codes(self):
        for _ in range(auth.TOTP_FAILURES_PER_LOCK):
            _reset_limits()
            await _login(self.db, "admin@example.com", code=_wrong(self.secret))
        self.db.activitylog.create.reset_mock()
        _reset_limits()
        r = await _login(self.db, "admin@example.com", code=_code(self.secret))
        self.assertEqual(r.status_code, 429)
        await self._fails("totp_locked", r, ADMIN_ID)

    async def test_a_wrong_code_while_turning_two_factor_on(self):
        admin = _user(ADMIN_ID, "admin", "new-admin@example.com")
        self.db = _db(admin)
        setup_token = (await _login(self.db, "new-admin@example.com")).json()["detail"]["setupToken"]
        secret = (await _call(self.db, "POST", "/api/auth/totp/setup", token=setup_token)).json()["secret"]
        r = await _call(self.db, "POST", "/api/auth/totp/enable", token=setup_token, json_body={"code": _wrong(secret)})
        self.assertEqual(r.status_code, 400)
        await self._fails("totp_invalid", r, ADMIN_ID)

    async def test_too_many_codes_while_turning_two_factor_on(self):
        admin = _user(ADMIN_ID, "admin", "new-admin@example.com")
        self.db = _db(admin)
        setup_token = (await _login(self.db, "new-admin@example.com")).json()["detail"]["setupToken"]
        self.db.activitylog.create.reset_mock()
        statuses = []
        for _ in range(auth._LOGIN_MAX_ATTEMPTS + 2):
            r = await _call(self.db, "POST", "/api/auth/totp/enable", token=setup_token, json_body={"code": "000000"})
            statuses.append(r.status_code)
        self.assertEqual(statuses[-1], 429)
        rows = [x for x in _sign_in_rows(self.db) if x["details"]["reason"] == "rate_limited"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["userId"], ADMIN_ID)


class NothingSecretIsStored(Base):
    async def test_no_row_holds_a_password_token_code_or_typed_email(self):
        tokens = []
        wrong_code = _wrong(self.secret)
        attempts = [
            ("cust@example.com", PASSWORD, None),
            ("cust@example.com", "a-wrong-password-9", None),
            (UNKNOWN_EMAIL, "an-unknown-password-7", None),
            ("admin@example.com", PASSWORD, wrong_code),
            ("admin@example.com", PASSWORD, _code(self.secret)),
        ]
        for email, password, code in attempts:
            _reset_limits()
            r = await _login(self.db, email, password=password, code=code)
            if r.status_code == 200:
                tokens.append(r.json()["access_token"])
        for token in tokens:
            await _call(self.db, "POST", "/api/auth/logout", token=token)
        rows = _sign_in_rows(self.db)
        self.assertEqual(len(rows), len(attempts) + len(tokens))
        dumped = json.dumps(rows, default=str).lower()
        for secret in [PASSWORD, "a-wrong-password-9", "an-unknown-password-7", wrong_code,
                       _code(self.secret), HASH, *tokens]:
            self.assertNotIn(secret.lower(), dumped)
        for email in (UNKNOWN_EMAIL, "cust@example.com", "admin@example.com"):
            self.assertNotIn(email.lower(), dumped)


class AnswersDoNotChange(Base):
    async def test_no_account_and_wrong_password_answer_alike(self):
        unknown = await _login(self.db, UNKNOWN_EMAIL)
        _reset_limits()
        wrong = await _login(self.db, "cust@example.com", password="not-the-password")
        self.assertEqual(unknown.status_code, wrong.status_code)
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(unknown.content, wrong.content)
        self.assertEqual(unknown.json(), {"detail": "Invalid email or password"})
        self.assertEqual(unknown.headers.get("www-authenticate"), wrong.headers.get("www-authenticate"))
        # Both wrote exactly one row, through the same call.
        self.assertEqual([r["details"]["reason"] for r in _sign_in_rows(self.db)], ["no_account", "wrong_password"])


class SameWorkWhetherOrNotTheAccountExists(Base):
    """An unknown email used to skip bcrypt and answer faster than a wrong
    password. Counted, not timed: a wall-clock test would be flaky."""

    async def _checks(self, email, password="not-the-password"):
        _reset_limits()
        with patch.object(auth, "verify_password", wraps=auth.verify_password) as check:
            r = await _login(self.db, email, password=password)
        return r, check

    async def test_one_bcrypt_check_on_every_refused_path(self):
        self.staff.passwordHash = None  # disabled: no password to check
        answers = []
        for email in (UNKNOWN_EMAIL, "staff@example.com", "cust@example.com"):
            with self.subTest(email=email):
                r, check = await self._checks(email)
                self.assertEqual(check.call_count, 1)
                answers.append((r.status_code, r.content, r.headers.get("www-authenticate")))
        self.assertEqual(len(set(answers)), 1, answers)
        self.assertEqual(answers[0][0], 401)
        _, check = await self._checks(UNKNOWN_EMAIL)
        self.assertEqual(check.call_args.args[1], auth._DUMMY_PASSWORD_HASH)

    async def test_a_right_password_is_still_one_check_and_signs_in(self):
        r, check = await self._checks("cust@example.com", password=PASSWORD)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(check.call_count, 1)

    def test_the_dummy_hash_costs_what_a_real_one_does(self):
        cost = lambda h: h.split("$")[2]  # noqa: E731  "$2b$12$..." -> "12"
        self.assertEqual(cost(auth._DUMMY_PASSWORD_HASH), cost(auth.get_password_hash("x")))
        self.assertFalse(auth.verify_password("", auth._DUMMY_PASSWORD_HASH))


class BcryptOffTheEventLoop(Base):
    """bcrypt (~0.3 s) ran on the event loop, holding up every other request
    on the instance; since the dummy-hash check, unknown emails paid it too."""

    async def _thread_targets(self, coro):
        with patch("asyncio.to_thread", wraps=asyncio.to_thread) as to_thread:
            r = await coro
        return r, [c.args[0] for c in to_thread.call_args_list]

    async def test_login_checks_the_password_in_a_thread(self):
        for email in (UNKNOWN_EMAIL, "cust@example.com"):
            with self.subTest(email=email):
                _reset_limits()
                r, targets = await self._thread_targets(_login(self.db, email, password="not-the-password"))
                self.assertEqual(r.status_code, 401)
                self.assertIn(auth.verify_password, targets)

    async def test_a_slow_check_does_not_stall_other_work(self):
        def slow_check(*_):
            time.sleep(1.0)
            return False

        ticks = 0

        async def ticker():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.01)
                ticks += 1

        tick_task = asyncio.create_task(ticker())
        try:
            with patch.object(auth, "verify_password", slow_check):
                r = await _login(self.db, UNKNOWN_EMAIL)
        finally:
            tick_task.cancel()
        self.assertEqual(r.status_code, 401)
        # Blocked, it ticks only around the request (7 times when measured);
        # free, about 60 times in that second.
        self.assertGreaterEqual(ticks, 30)

    async def test_hashing_a_new_password_runs_in_a_thread(self):
        r, targets = await self._thread_targets(_call(self.db, "POST", "/api/auth/register", json_body={
            "name": "New", "email": "new@example.com", "password": PASSWORD, "confirm_password": PASSWORD,
        }))
        self.assertEqual(r.status_code, 201, r.text)
        self.assertIn(auth.get_password_hash, targets)

    async def test_totp_setup_checks_the_password_in_a_thread(self):
        r, targets = await self._thread_targets(_call(
            self.db, "POST", "/api/auth/totp/setup", token=_staff_token(STAFF_ID, "internal"),
            json_body={"password": PASSWORD},
        ))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn(auth.verify_password, targets)

    async def test_a_reset_hashes_in_a_thread(self):
        from app.services.account_tokens import password_reset_tokens
        with patch.object(auth, "_tell_password_changed", AsyncMock()):  # no email from a test
            r, targets = await self._thread_targets(_call(self.db, "POST", "/api/auth/reset-password", json_body={
                "token": password_reset_tokens.issue(self.customer), "password": "a-brand-new-password",
            }))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn(auth.get_password_hash, targets)


class SignInLimitsStayApart(Base):
    async def test_a_sign_out_never_sweeps_the_reset_email_cap(self):
        # A 15-minute cap's key, idle for 2 minutes: a 60 s sweep would drop it.
        auth._capped_attempts["reset-cap"].append(time.monotonic() - 120)
        for i in range(auth._CAPPED_SWEEP_SIZE + 1):
            auth._sign_in_limits[f"k{i}"].append(time.monotonic() - 120)
        token = auth.issue_access_token(CUSTOMER_ID, "customer", HASH)
        self.assertEqual((await _call(self.db, "POST", "/api/auth/logout", token=token)).status_code, 204)
        self.assertIn("reset-cap", auth._capped_attempts)
        self.assertLess(len(auth._sign_in_limits), 10, "its own store was swept")


class OneAddressManyEmails(Base):
    async def test_the_31st_login_from_one_address_is_refused_before_any_password_check(self):
        for i in range(30):  # LOGINS_PER_IP_PER_MINUTE
            r = await _login(self.db, f"guess{i}@example.com")
            self.assertEqual(r.status_code, 401, (i, r.text))
        with patch.object(auth, "verify_password", wraps=auth.verify_password) as check:
            r = await _login(self.db, "guess-last@example.com")
        self.assertEqual(r.status_code, 429)
        detail = r.json()["detail"]
        self.assertEqual(detail, "Too many sign-in attempts from your network. Try again in a minute.")
        self.assertNotIn("account", detail)  # it is the address, not one account
        self.assertNotIn("30", detail)  # never how many are allowed (the repo is public)
        check.assert_not_called()
        last = _sign_in_rows(self.db)[-1]
        self.assertEqual((last["action"], last["details"]["reason"]), ("login_failed", "rate_limited"))

    async def test_a_spray_of_new_emails_past_the_cap_leaves_one_row(self):
        # Re-review: dedupe was per (address, email hash), so each new email
        # past the cap wrote a permanent row (130 emails gave 100 rows).
        statuses = []
        for i in range(130):
            statuses.append((await _login(self.db, f"nobody{i}@example.com", password="x-guess-123")).status_code)
        self.assertEqual((statuses.count(401), statuses.count(429)), (30, 100))
        limited = [r for r in _sign_in_rows(self.db) if r["details"].get("reason") == "rate_limited"]
        self.assertEqual(len(limited), 1, limited)
        self.assertEqual(limited[0]["details"]["limit"], "address")

    async def test_past_the_cap_a_request_writes_no_login_attempts_row(self):
        from test_shared_login_rate_limit import FakeAttempts
        self.db.loginattempt = FakeAttempts()
        for i in range(30):
            self.assertEqual((await _login(self.db, f"guess{i}@example.com")).status_code, 401)
        written = len(self.db.loginattempt.rows)
        for i in range(20):
            self.assertEqual((await _login(self.db, f"more{i}@example.com")).status_code, 429)
        self.assertEqual(len(self.db.loginattempt.rows), written)
        limited = [r for r in _sign_in_rows(self.db) if r["details"].get("reason") == "rate_limited"]
        self.assertEqual(len(limited), 1)

    async def test_the_per_email_limit_still_logs_per_account(self):
        for _ in range(auth._LOGIN_MAX_ATTEMPTS + 3):
            await _login(self.db, "cust@example.com", password="wrong-one")
        limited = [r for r in _sign_in_rows(self.db) if r["details"].get("reason") == "rate_limited"]
        self.assertEqual([r["details"]["limit"] for r in limited], ["account"])

    async def test_another_address_keeps_its_own_budget(self):
        for i in range(30):
            await _login(self.db, f"guess{i}@example.com")
        r = await _login(self.db, "cust@example.com", client=("198.51.100.20", 5000))
        self.assertEqual(r.status_code, 200, r.text)


class PasswordsBcryptCannotTake(Base):
    """bcrypt 5 raises ValueError past 72 bytes: login answered 500, and the
    error report carried the password in its frame variables."""
    LONG = "é" * 37  # 74 bytes, 37 characters

    async def test_login_refuses_it_like_a_wrong_password_after_one_check(self):
        answers = []
        for email, reason in ((UNKNOWN_EMAIL, "no_account"), ("cust@example.com", "wrong_password")):
            with self.subTest(email=email):
                _reset_limits()
                self.db.activitylog.create.reset_mock()
                with patch.object(auth, "verify_password", wraps=auth.verify_password) as check:
                    r = await _login(self.db, email, password=self.LONG)
                self.assertEqual(r.status_code, 401, r.text)
                self.assertEqual(check.call_count, 1)
                self.assertEqual(check.call_args.args[1], auth._DUMMY_PASSWORD_HASH)
                self.assertEqual(_sign_in_rows(self.db)[-1]["details"]["reason"], reason)
                answers.append((r.status_code, r.content))
        _reset_limits()
        wrong = await _login(self.db, "cust@example.com", password="not-the-password")
        self.assertEqual(set(answers), {(wrong.status_code, wrong.content)})

    async def test_exactly_72_bytes_still_signs_in(self):
        fits = "é" * 36  # 72 bytes
        self.customer.passwordHash = auth.get_password_hash(fits)
        r = await _login(self.db, "cust@example.com", password=fits)
        self.assertEqual(r.status_code, 200, r.text)

    async def test_setting_one_is_a_clear_400(self):
        from app.services.account_tokens import password_reset_tokens
        calls = {
            "register": ("/api/auth/register", None, {"name": "N", "email": "n@example.com",
                                                      "password": self.LONG, "confirm_password": self.LONG}),
            "reset": ("/api/auth/reset-password", None, {"token": password_reset_tokens.issue(self.customer),
                                                         "password": self.LONG}),
            "add staff": ("/api/auth/staff/register", "admin", {"name": "N", "email": "s2@example.com",
                                                                "password": self.LONG, "confirm_password": self.LONG}),
        }
        admin = _user(ADMIN_ID, "admin", "admin@example.com")  # an admin session (no code needed for a token)
        self.db.user.rows[ADMIN_ID] = admin
        for name, (path, who, body) in calls.items():
            with self.subTest(path=name):
                _reset_limits()
                token = _staff_token(ADMIN_ID, "admin") if who else None
                r = await _call(self.db, "POST", path, token=token, json_body=body)
                self.assertEqual(r.status_code, 400, r.text)
                self.assertIn("at most 72 characters", r.json()["detail"])

    async def test_totp_setup_with_one_is_a_401_not_a_500(self):
        r = await _call(self.db, "POST", "/api/auth/totp/setup", token=_staff_token(STAFF_ID, "internal"),
                        json_body={"password": self.LONG})
        self.assertEqual(r.status_code, 401, r.text)


class LoggingNeverBreaksSignIn(Base):
    def setUp(self):
        super().setUp()
        self.db.activitylog.create = AsyncMock(side_effect=RuntimeError(f"db down {PASSWORD} cust@example.com"))

    async def test_sign_in_and_out_still_work(self):
        with self.assertLogs(auth.logger, level=logging.WARNING) as logs:
            ok = await _login(self.db, "cust@example.com")
            _reset_limits()
            bad = await _login(self.db, UNKNOWN_EMAIL)
            out = await _call(self.db, "POST", "/api/auth/logout", token=ok.json()["access_token"])
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertIn("access_token", ok.json())
        self.assertEqual((bad.status_code, bad.json()), (401, {"detail": "Invalid email or password"}))
        self.assertEqual(out.status_code, 204)
        text = "\n".join(logs.output).lower()
        self.assertIn("could not record login_succeeded", text)
        for secret in (PASSWORD, "cust@example.com", UNKNOWN_EMAIL.lower(), "db down"):
            self.assertNotIn(secret.lower(), text)

    async def test_a_broken_request_detail_does_not_break_sign_in(self):
        with patch.object(auth, "_client_details", side_effect=RuntimeError("boom")):
            r = await _login(self.db, "cust@example.com")
        self.assertEqual(r.status_code, 200, r.text)


class TrustedProxyAddress(Base):
    """The recorded address is uvicorn's, under the Dockerfile's trusted range."""

    def _proxied(self):
        return ProxyHeadersMiddleware(app, trusted_hosts=TRUSTED)

    async def test_a_spoofed_forwarded_for_from_an_untrusted_peer_is_ignored(self):
        r = await _login(self.db, "cust@example.com", asgi=self._proxied(), client=("198.51.100.9", 4000),
                         headers={"X-Forwarded-For": "203.0.113.77"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assert_one("login_succeeded", ip="198.51.100.9")

    async def test_behind_cloud_run_the_real_client_is_recorded(self):
        r = await _login(self.db, UNKNOWN_EMAIL, asgi=self._proxied(), client=("169.254.169.126", 4000),
                         headers={"X-Forwarded-For": "203.0.113.77, 198.51.100.9"})
        self.assertEqual(r.status_code, 401)
        self.assert_one("login_failed", ip="198.51.100.9")

    async def test_logout_uses_the_same_rule(self):
        token = auth.issue_access_token(CUSTOMER_ID, "customer", HASH)
        r = await _call(self.db, "POST", "/api/auth/logout", token=token, asgi=self._proxied(),
                        client=("198.51.100.9", 4000), headers={"X-Forwarded-For": "203.0.113.77"})
        self.assertEqual(r.status_code, 204)
        self.assert_one("logout", ip="198.51.100.9")


if __name__ == "__main__":
    unittest.main()
