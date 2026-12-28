"""Forgot / reset password (Metorite 1557): POST /api/auth/forgot-password and
POST /api/auth/reset-password.

A forgotten password is recovered by an emailed link that works once, for 15
minutes. A reset never signs anyone in: the person signs in afterwards on their
usual page, so a staff account's two-factor login still applies.

Through the real routes; only the users table (and the email send) is faked.
"""

import os
import re
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

import asyncio  # noqa: E402
import time  # noqa: E402

import jwt  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import auth  # noqa: E402
from app.services import totp  # noqa: E402
from main import app  # noqa: E402

OLD = "old-password-1"
NEW = "new-password-2"
EMAIL = "asha@example.com"

# /forgot-password pads every answer to a minimum time (3 s in the app);
# short here so the suite stays quick. The timing tests set their own.
_floor = patch.object(auth, "FORGOT_MIN_RESPONSE_SECONDS", 0.01, create=True)
# No real email from any test: with SMTP_HOST empty, send_email only logs.
_no_smtp = patch.dict(os.environ, {"SMTP_HOST": ""})


def setUpModule():
    _floor.start()
    _no_smtp.start()


def tearDownModule():
    _floor.stop()
    _no_smtp.stop()


def _tokens():
    # Imported here, not at the top, so each test fails on its own (rather
    # than the whole file failing to import) where this module doesn't exist.
    from app.services.account_tokens import password_reset_tokens
    return password_reset_tokens


def _user(role="customer", *, totp_on=False, password=OLD):
    secret = totp.generate_secret() if totp_on else None
    return SimpleNamespace(
        id="u1", name="Asha", email=EMAIL, phone=None, company=None, role=role,
        passwordHash=auth.get_password_hash(password) if password else None,
        createdAt=datetime(2026, 1, 1),
        totpSecret=totp.encrypt_secret(secret) if secret else None,
        totpEnabledAt=datetime(2026, 6, 1) if totp_on else None,
        totpLastStep=None, totpFailedCount=0, totpLockedUntil=None,
    )


def _attempts_table(db):
    """A working login_attempts table: rows of (key, createdAt)."""
    rows = []

    def matching(where):
        since = where["createdAt"]["gte"]
        return [r for r in rows if r["key"] == where["key"] and r["createdAt"] >= since]

    async def count(where):
        return len(matching(where))

    async def create(data):
        rows.append(dict(data))

    db.loginattempt.count = AsyncMock(side_effect=count)
    db.loginattempt.create = AsyncMock(side_effect=create)
    db.loginattempt.delete_many = AsyncMock()
    db.loginattempt.rows = rows


def _db(user):
    """One account; find_unique by email or id, writes land on the object."""
    db = MagicMock()

    async def find_unique(where):
        if user is None:
            return None
        if where.get("id") == user.id or where.get("email") == user.email:
            return user
        return None

    async def update(where, data):
        for k, v in data.items():
            setattr(user, k, v)
        return user

    async def update_many(where, data):
        if where.get("id") != user.id or ("passwordHash" in where and where["passwordHash"] != user.passwordHash):
            return 0
        for k, v in data.items():
            setattr(user, k, v)
        return 1

    async def find_many(where, take=None, **_):
        # Exact, or Prisma's {"equals": ..., "mode": "insensitive"} filter
        # (an any-case lookup, as #683 would make login's).
        wanted = where.get("email")
        if user is None or wanted is None:
            return []
        if isinstance(wanted, dict):
            value = wanted.get("equals", "").replace("\\%", "%").replace("\\_", "_")
            hit = value.lower() == (user.email or "").lower() if wanted.get("mode") == "insensitive" else value == user.email
        else:
            hit = wanted == user.email
        return [user] if hit else []

    db.user.find_unique = AsyncMock(side_effect=find_unique)
    db.user.find_many = AsyncMock(side_effect=find_many)
    db.user.update = AsyncMock(side_effect=update)
    db.user.update_many = AsyncMock(side_effect=update_many)
    db.activitylog.create = AsyncMock()
    _attempts_table(db)
    return db


async def _call(db, method, path, *, token=None, json=None, ip="10.0.0.1", reset_limits=True):
    if reset_limits:
        auth._login_attempts.clear()
        auth._capped_attempts.clear()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with patch("app.api.routes.auth.db", db):
        transport = ASGITransport(app=app, client=(ip, 5000))
        async with AsyncClient(transport=transport, base_url="http://t") as c:
            return await c.request(method, path, headers=headers, json=json)


def _reset(db, token, password=NEW, **kw):
    return _call(db, "POST", "/api/auth/reset-password", json={"token": token, "password": password}, **kw)


class ForgotPassword(unittest.IsolatedAsyncioTestCase):
    async def test_known_and_unknown_emails_get_the_same_answer(self):
        answers = {}
        for name, user in (("known", _user()), ("unknown", None)):
            sent = AsyncMock(return_value=True)
            with patch("app.services.account_mail.send_password_reset_email", sent):
                r = await _call(_db(user), "POST", "/api/auth/forgot-password", json={"email": EMAIL})
            answers[name] = (r.status_code, r.json())
            if user is not None:
                self.assertEqual(sent.await_count, 1, "a known account gets exactly one email")
                self.assertIs(sent.await_args.args[0], user)
            else:
                self.assertEqual(sent.await_count, 0, "an unknown email gets none")
        self.assertEqual(answers["known"], answers["unknown"])
        self.assertEqual(answers["known"][0], 200)

    async def test_the_email_is_sent_before_the_answer(self):
        # Cloud Run may stop the CPU once the response is out, so a send left
        # for afterwards can stall or be lost.
        for user, expected in ((_user(), 1), (None, 0), (_user("internal", password=None), 0)):
            sent = AsyncMock(return_value=True)
            request = SimpleNamespace(client=SimpleNamespace(host="10.0.0.9"))
            auth._login_attempts.clear()
            auth._capped_attempts.clear()
            with patch("app.api.routes.auth.db", _db(user)), \
                 patch("app.services.account_mail.send_password_reset_email", sent):
                body = await auth.forgot_password(auth.ForgotPasswordRequest(email=EMAIL), request)
                # Checked before the patch ends: nothing may still be pending.
                self.assertEqual(sent.await_count, expected)
            self.assertEqual(body, {"message": auth._RESET_LINK_SENT})

    async def test_every_answer_takes_at_least_the_minimum_time(self):
        floor = 0.3
        capped_db = _db(_user())
        limited_db = _db(_user())
        # The (IP, email) limit already used up in the shared table: a 429.
        key = auth._attempt_key("10.0.0.1", f"<forgot>:{EMAIL}")
        for _ in range(auth._LOGIN_MAX_ATTEMPTS):
            limited_db.loginattempt.rows.append({"key": key, "createdAt": datetime.now(timezone.utc)})
        cases = {
            "known": (_db(_user()), 200),
            "unknown": (_db(None), 200),
            "no password": (_db(_user("internal", password=None)), 200),
            "staff without two-factor": (_db(_user("internal")), 200),
            "over the address cap": (capped_db, 200),
            "over the per-IP limit": (limited_db, 429),
        }
        with patch.object(auth, "FORGOT_MIN_RESPONSE_SECONDS", floor), \
             patch("app.services.account_mail.send_password_reset_email", AsyncMock(return_value=True)), \
             patch("app.services.account_mail.send_ask_an_admin_email", AsyncMock(return_value=True)):
            for name, (db, expected) in cases.items():
                with self.subTest(case=name), patch.object(
                    auth, "RESET_EMAILS_PER_ADDRESS", 0 if db is capped_db else 3,
                ):
                    started = time.monotonic()
                    r = await _call(db, "POST", "/api/auth/forgot-password", json={"email": EMAIL})
                    elapsed = time.monotonic() - started
                    self.assertEqual(r.status_code, expected, r.text)
                    self.assertGreaterEqual(elapsed, floor)

    async def test_a_send_that_fails_or_hangs_gets_the_same_answer(self):
        async def hang(user):
            await asyncio.sleep(5)

        for name, send in (("raises", AsyncMock(side_effect=RuntimeError("smtp down"))), ("hangs", hang)):
            with self.subTest(send=name), \
                 patch.object(auth, "FORGOT_SEND_TIMEOUT_SECONDS", 0.05), \
                 patch("app.services.account_mail.send_password_reset_email", send):
                started = time.monotonic()
                r = await _call(_db(_user()), "POST", "/api/auth/forgot-password", json={"email": EMAIL})
                self.assertEqual((r.status_code, r.json()), (200, {"message": auth._RESET_LINK_SENT}))
                self.assertLess(time.monotonic() - started, 2, "a hung send is cut off")

    async def test_the_email_carries_a_link_that_resets_the_password(self):
        user = _user()
        send = AsyncMock(return_value=True)
        with patch.dict(os.environ, {"FRONTEND_URL": "https://quotes.example.com/"}), \
             patch("app.services.account_mail.send_email_async", send), \
             patch("app.services.account_mail.no_reply_identity", AsyncMock(return_value=(None, None, None))):
            from app.services.account_mail import send_password_reset_email
            self.assertTrue(await send_password_reset_email(user))
        body = send.await_args.kwargs["body"]
        self.assertEqual(send.await_args.kwargs["to"], EMAIL)
        match = re.search(r"https://quotes\.example\.com/reset-password\?token=(\S+)", body)
        self.assertIsNotNone(match, body)
        r = await _reset(_db(user), match.group(1))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(auth.verify_password(NEW, user.passwordHash))

    async def test_a_failed_send_never_raises(self):
        with patch("app.services.account_mail.send_email_async", AsyncMock(side_effect=OSError("smtp down"))), \
             patch("app.services.account_mail.no_reply_identity", AsyncMock(return_value=(None, None, None))):
            from app.services.account_mail import send_password_reset_email
            self.assertFalse(await send_password_reset_email(_user()))

    async def test_a_disabled_account_gets_no_link(self):
        sent = AsyncMock(return_value=True)
        with patch("app.services.account_mail.send_password_reset_email", sent):
            r = await _call(_db(_user("internal", password=None)), "POST", "/api/auth/forgot-password", json={"email": EMAIL})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(sent.await_count, 0)

    async def test_forgot_finds_exactly_the_accounts_login_finds(self):
        # Compared by what happens, not by which query runs: for each way of
        # typing the stored address, login signs in exactly when forgot
        # sends a link. If login's lookup changes (say to any letter case)
        # and forgot's doesn't, this fails.
        for typed in (EMAIL, "Asha@example.com", "ASHA@EXAMPLE.COM", " asha@example.com", "other@example.com"):
            with self.subTest(typed=typed):
                with patch.object(auth, "ADMIN_TOTP_REQUIRED", False):
                    login = await _call(_db(_user()), "POST", "/api/auth/login", json={"email": typed, "password": OLD})
                sent = AsyncMock(return_value=True)
                with patch("app.services.account_mail.send_password_reset_email", sent):
                    forgot = await _call(_db(_user()), "POST", "/api/auth/forgot-password", json={"email": typed})
                self.assertIn(login.status_code, (200, 401, 422), login.text)
                self.assertEqual(forgot.status_code, 422 if login.status_code == 422 else 200, forgot.text)
                self.assertEqual(
                    login.status_code == 200, sent.await_count == 1,
                    f"login {'finds' if login.status_code == 200 else 'does not find'} {typed!r}, "
                    f"forgot {'sends' if sent.await_count else 'does not send'} a link",
                )


class ResetPassword(unittest.IsolatedAsyncioTestCase):
    async def test_a_link_resets_the_password_once(self):
        user = _user()
        db = _db(user)
        token = _tokens().issue(user)
        r = await _reset(db, token)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(auth.verify_password(NEW, user.passwordHash))
        after_first = user.passwordHash

        r = await _reset(db, token, password="third-password-3")
        self.assertEqual(r.status_code, 400)
        self.assertIn("expired or was already used", r.json()["detail"])
        self.assertEqual(user.passwordHash, after_first)

    async def test_a_password_changed_between_the_check_and_the_write_wins(self):
        # The row is read (and the link checked) before another request sets
        # a new password; the write must then match nothing.
        real = _user()
        stale = SimpleNamespace(**vars(real))
        real.passwordHash = auth.get_password_hash("concurrent-password-7")
        concurrent = real.passwordHash
        db = _db(real)
        db.user.find_unique = AsyncMock(return_value=stale)
        send = AsyncMock(return_value=True)
        with patch("app.services.account_mail.send_email_async", send):
            r = await _reset(db, _tokens().issue(stale))
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("expired or was already used", r.json()["detail"])
        self.assertEqual(real.passwordHash, concurrent, "the other request's password stays")
        self.assertEqual(db.user.update_many.await_count, 1)
        db.user.update.assert_not_awaited()
        db.activitylog.create.assert_not_awaited()
        send.assert_not_awaited()

    async def test_a_link_lasts_15_minutes(self):
        user = _user()
        before = user.passwordHash
        db = _db(user)
        token = _tokens().issue(user, now=datetime.now(timezone.utc) - timedelta(minutes=16))
        r = await _reset(db, token)
        self.assertEqual(r.status_code, 400, "16 minutes old: refused")
        self.assertEqual(user.passwordHash, before)
        db.user.update_many.assert_not_awaited()

        token = _tokens().issue(user, now=datetime.now(timezone.utc) - timedelta(minutes=14))
        r = await _reset(db, token)
        self.assertEqual(r.status_code, 200, f"14 minutes old: still works. {r.text}")

    async def test_an_older_link_stops_working_once_a_newer_one_is_used(self):
        user = _user()
        db = _db(user)
        older = _tokens().issue(user, now=datetime.now(timezone.utc) - timedelta(minutes=5))
        newer = _tokens().issue(user)
        self.assertEqual((await _reset(db, newer)).status_code, 200)
        r = await _reset(db, older, password="changed-password-9")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(auth.verify_password(NEW, user.passwordHash))

    async def test_a_link_stops_working_once_the_password_is_changed_another_way(self):
        # E.g. an admin sets a password, or a database fix: any new hash.
        user = _user()
        link = _tokens().issue(user)
        user.passwordHash = auth.get_password_hash("set-by-an-admin-9")
        r = await _reset(_db(user), link)
        self.assertEqual(r.status_code, 400)
        self.assertTrue(auth.verify_password("set-by-an-admin-9", user.passwordHash))

    async def test_a_link_issued_while_an_account_had_a_password_cannot_revive_it_once_disabled(self):
        user = _user("internal")
        link = _tokens().issue(user)
        user.passwordHash = None  # an admin disabled the account
        r = await _reset(_db(user), link)
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(user.passwordHash)

    async def test_tokens_of_another_kind_are_refused_both_ways(self):
        user = _user()
        db = _db(user)
        session = auth.issue_access_token(user.id, user.role, user.passwordHash)
        r = await _reset(db, session)
        self.assertEqual(r.status_code, 400, "a login token is not a reset link")
        forged = jwt.encode({"sub": user.id, "aud": "something-else", "exp": datetime.now(timezone.utc) + timedelta(hours=1),
                             "pwf": auth.password_fingerprint(user.passwordHash)}, auth.SECRET_KEY, algorithm=auth.ALGORITHM)
        self.assertEqual((await _reset(db, forged)).status_code, 400, "another audience is not a reset link")
        self.assertEqual((await _reset(db, "not-a-token")).status_code, 400)
        db.user.update_many.assert_not_awaited()

        link = _tokens().issue(user)
        r = await _call(db, "GET", "/api/auth/me", token=link)
        self.assertEqual(r.status_code, 401, "a reset link is not a login")

    async def test_a_short_password_is_refused_and_nothing_is_written(self):
        user = _user()
        before = user.passwordHash
        db = _db(user)
        r = await _reset(db, _tokens().issue(user), password="short")
        self.assertEqual(r.status_code, 400)
        self.assertIn(f"at least {auth.MIN_PASSWORD_LENGTH} characters", r.json()["detail"])
        self.assertEqual(user.passwordHash, before)
        db.user.update_many.assert_not_awaited()
        db.user.update.assert_not_awaited()

    async def test_a_reset_never_signs_anyone_in(self):
        cases = (("admin", True, "staff"), ("internal", True, "staff"), ("customer", False, "customer"))
        for role, totp_on, sign_in in cases:
            with self.subTest(role=role, totp=totp_on):
                user = _user(role, totp_on=totp_on)
                db = _db(user)
                r = await _reset(db, _tokens().issue(user))
                self.assertEqual(r.status_code, 200, r.text)
                body = r.json()
                self.assertEqual(set(body), {"message", "signIn"})
                self.assertEqual(body["signIn"], sign_in)
                self.assertNotIn("access_token", r.text)
                self.assertNotIn("setupToken", r.text)

    async def test_two_factor_login_still_applies_after_a_reset(self):
        user = _user("admin", totp_on=True)
        db = _db(user)
        self.assertEqual((await _reset(db, _tokens().issue(user))).status_code, 200)
        r = await _call(db, "POST", "/api/auth/login", json={"email": EMAIL, "password": NEW})
        self.assertEqual(r.status_code, 401, r.text)
        self.assertEqual(r.json()["detail"]["code"], "totp_required")

    async def test_every_older_session_ends(self):
        user = _user()
        db = _db(user)
        old_session = auth.issue_access_token(user.id, user.role, user.passwordHash)
        self.assertEqual((await _call(db, "GET", "/api/auth/me", token=old_session)).status_code, 200)
        self.assertEqual((await _reset(db, _tokens().issue(user))).status_code, 200)
        r = await _call(db, "GET", "/api/auth/me", token=old_session)
        self.assertEqual(r.status_code, 401)

    async def test_the_reset_is_logged_without_the_link(self):
        user = _user()
        db = _db(user)
        token = _tokens().issue(user)
        self.assertEqual((await _reset(db, token)).status_code, 200)
        data = db.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(data["action"], "password_reset")
        self.assertNotIn(token, repr(data))


class PasswordChangedEmail(unittest.IsolatedAsyncioTestCase):
    """After a reset, the account's stored address hears of it."""

    SUPPORT = ("support@fracktal.example", "Fracktal Support", "support@fracktal.example")

    async def _change(self, how, user, db):
        return await _reset(db, _tokens().issue(user))

    async def test_one_email_to_the_stored_address(self):
        for how in ("reset",):
            with self.subTest(how=how):
                user = _user()
                send = AsyncMock(return_value=True)
                with patch.dict(os.environ, {"FRONTEND_URL": "https://quotes.example.com"}), \
                     patch("app.services.account_mail.send_email_async", send), \
                     patch("app.services.account_mail.support_identity", AsyncMock(return_value=self.SUPPORT)), \
                     patch("app.services.account_mail.no_reply_identity", AsyncMock(return_value=(None, None, None))):
                    r = await self._change(how, user, _db(user))
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(send.await_count, 1)
                sent = send.await_args.kwargs
                self.assertEqual(sent["to"], EMAIL)
                self.assertEqual(sent["subject"], "Your Fracktal password was changed")
                self.assertEqual((sent["from_address"], sent["reply_to"]), (self.SUPPORT[0], self.SUPPORT[2]))
                self.assertIn("If this wasn't you, reset your password now and contact us", sent["body"])
                self.assertIn("https://quotes.example.com/forgot-password", sent["body"])
                self.assertRegex(sent["body"], r"on \d\d [A-Z][a-z]{2} \d{4} at \d\d:\d\d IST")
                self.assertIn(self.SUPPORT[2], sent["body"])
                self.assertNotIn("token=", sent["body"])

    async def test_the_time_is_indian_time(self):
        from app.services.account_mail import send_password_changed_email
        send = AsyncMock(return_value=True)
        with patch("app.services.account_mail.send_email_async", send), \
             patch("app.services.account_mail.support_identity", AsyncMock(return_value=(None, None, None))):
            # 19:00 UTC on 23 Dec is 00:30 IST on 24 Dec.
            await send_password_changed_email(_user(), datetime(2026, 12, 23, 19, 0, tzinfo=timezone.utc))
        self.assertIn("on 24 Dec 2026 at 00:30 IST", send.await_args.kwargs["body"])

    async def test_a_failed_or_hung_email_never_fails_the_change(self):
        async def hang(**_):
            await asyncio.sleep(5)

        for how in ("reset",):
            for name, send in (("raises", AsyncMock(side_effect=OSError("smtp down"))), ("hangs", hang)):
                with self.subTest(how=how, send=name):
                    user = _user()
                    with patch.object(auth, "PASSWORD_CHANGED_EMAIL_TIMEOUT_SECONDS", 0.05, create=True), \
                         patch("app.services.account_mail.send_email_async", send), \
                         patch("app.services.account_mail.support_identity", AsyncMock(side_effect=RuntimeError("no settings"))):
                        started = time.monotonic()
                        r = await self._change(how, user, _db(user))
                    self.assertEqual(r.status_code, 200, r.text)
                    self.assertTrue(auth.verify_password(NEW, user.passwordHash))
                    self.assertLess(time.monotonic() - started, 3)

class StaffSelfReset(unittest.IsolatedAsyncioTestCase):
    """Owner decision 2026-12-28: customers may reset by email; staff only
    with two-factor login on. Staff without it are told to ask an admin."""

    IDENTITY = AsyncMock(return_value=(None, None, None))

    async def _forgot(self, user):
        send = AsyncMock(return_value=True)
        with patch("app.services.account_mail.send_email_async", send), \
             patch("app.services.account_mail.no_reply_identity", self.IDENTITY):
            r = await _call(_db(user), "POST", "/api/auth/forgot-password", json={"email": EMAIL})
        return (r.status_code, r.json()), send

    async def test_staff_without_two_factor_get_an_ask_an_admin_email_not_a_link(self):
        customer_answer, _ = await self._forgot(_user("customer"))
        for role in ("internal", "admin"):
            with self.subTest(role=role):
                answer, send = await self._forgot(_user(role))
                self.assertEqual(answer, customer_answer, "the same answer on screen")
                self.assertEqual(send.await_count, 1)
                mail = send.await_args.kwargs
                self.assertEqual(mail["to"], EMAIL)
                self.assertIn("Staff accounts without two-factor login can't reset their password by email.", mail["body"])
                self.assertIn("Ask an admin to help you sign in.", mail["body"])
                self.assertNotIn("temporary password", mail["body"])
                self.assertNotIn("token=", mail["body"])
                self.assertNotIn("reset-password", mail["body"])

    async def test_every_kind_of_account_gets_the_same_answer(self):
        answers = set()
        for user in (_user("customer"), _user("internal", totp_on=True), _user("admin"), _user("internal"),
                     _user("internal", password=None), None):
            answer, _ = await self._forgot(user)
            answers.add(repr(answer))
        self.assertEqual(len(answers), 1, answers)

    async def test_staff_with_two_factor_get_a_link_that_works(self):
        for role in ("internal", "admin"):
            with self.subTest(role=role):
                user = _user(role, totp_on=True)
                (status, _), send = await self._forgot(user)
                self.assertEqual(status, 200)
                self.assertEqual(send.await_count, 1)
                match = re.search(r"/reset-password\?token=(\S+)", send.await_args.kwargs["body"])
                self.assertIsNotNone(match)
                db = _db(user)
                r = await _reset(db, match.group(1))
                self.assertEqual(r.status_code, 200, r.text)
                self.assertNotIn("access_token", r.text)
                r = await _call(db, "POST", "/api/auth/login", json={"email": EMAIL, "password": NEW})
                self.assertEqual(r.status_code, 401, r.text)
                self.assertEqual(r.json()["detail"]["code"], "totp_required")

    async def test_a_link_stops_working_if_two_factor_is_turned_off(self):
        for role in ("internal", "admin"):
            with self.subTest(role=role):
                user = _user(role, totp_on=True)
                link = _tokens().issue(user)
                user.totpEnabledAt = None  # an admin reset their two-factor login
                before = user.passwordHash
                db = _db(user)
                r = await _reset(db, link)
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.json()["detail"], auth._RESET_LINK_BAD)
                self.assertEqual(user.passwordHash, before)
                db.user.update_many.assert_not_awaited()
                db.user.update.assert_not_awaited()
                db.activitylog.create.assert_not_awaited()

    async def test_two_factor_that_cannot_be_used_counts_as_off(self):
        # Switched on, but the secret is missing or no longer decrypts (the
        # key changed): login would clear it and let the password alone in.
        for role in ("internal", "admin"):
            for name, secret in (("undecryptable", "not-a-fernet-token"), ("empty", ""), ("missing", None)):
                with self.subTest(role=role, secret=name):
                    user = _user(role, totp_on=True)
                    user.totpSecret = secret
                    self.assertIsNotNone(user.totpEnabledAt)

                    (status, body), send = await self._forgot(user)
                    self.assertEqual((status, body), (200, {"message": auth._RESET_LINK_SENT}))
                    self.assertEqual(send.await_count, 1)
                    self.assertIn("Ask an admin to help you sign in.", send.await_args.kwargs["body"])
                    self.assertNotIn("token=", send.await_args.kwargs["body"])

                    before = user.passwordHash
                    db = _db(user)
                    r = await _reset(db, _tokens().issue(user))
                    self.assertEqual(r.status_code, 400)
                    self.assertEqual(r.json()["detail"], auth._RESET_LINK_BAD)
                    self.assertEqual(user.passwordHash, before)
                    db.user.update_many.assert_not_awaited()
                    db.user.update.assert_not_awaited()
                    db.activitylog.create.assert_not_awaited()


class RateLimits(unittest.IsolatedAsyncioTestCase):
    async def test_forgot_is_limited_per_ip_and_email(self):
        db = _db(_user())
        # reset_limits=True clears each instance-local count before every
        # request, as if each landed on a fresh instance: only the shared
        # table remembers.
        with patch("app.services.account_mail.send_password_reset_email", AsyncMock()):
            for _ in range(auth._LOGIN_MAX_ATTEMPTS):
                r = await _call(db, "POST", "/api/auth/forgot-password", json={"email": EMAIL}, reset_limits=True)
                self.assertEqual(r.status_code, 200)
            r = await _call(db, "POST", "/api/auth/forgot-password", json={"email": EMAIL}, reset_limits=True)
            self.assertEqual(r.status_code, 429)
            self.assertIn("Wait a minute", r.json()["detail"])
            # Not one bucket for everyone: another email, or another address, still works.
            r = await _call(db, "POST", "/api/auth/forgot-password", json={"email": "other@example.com"}, reset_limits=True)
            self.assertEqual(r.status_code, 200)
            r = await _call(db, "POST", "/api/auth/forgot-password", json={"email": EMAIL}, ip="10.0.0.2", reset_limits=True)
            self.assertEqual(r.status_code, 200)
        # Counted in the shared table, so every instance sees it; keys are hashed.
        self.assertTrue(db.loginattempt.rows)
        self.assertFalse(any(EMAIL in r["key"] or "10.0.0" in r["key"] for r in db.loginattempt.rows))

    async def _ask_from(self, db, ips, email=EMAIL, fresh_instances=True):
        # fresh_instances: every request as if on a new instance, so only the
        # shared table remembers earlier ones.
        sent = AsyncMock(return_value=True)
        answers = []
        with patch("app.services.account_mail.send_password_reset_email", sent):
            for ip in ips:
                r = await _call(db, "POST", "/api/auth/forgot-password", json={"email": email}, ip=ip, reset_limits=fresh_instances)
                answers.append((r.status_code, r.json()))
        return sent.await_count, answers

    async def test_a_fourth_request_for_one_address_sends_nothing_from_any_ip(self):
        auth._login_attempts.clear()
        auth._capped_attempts.clear()
        db = _db(_user())
        ips = [f"10.1.0.{n}" for n in range(1, 5)]
        sent, answers = await self._ask_from(db, ips)
        self.assertEqual(auth.RESET_EMAILS_PER_ADDRESS, 3)
        self.assertEqual(sent, 3, "the 4th request in 15 minutes sends nothing")
        self.assertEqual(len(set(map(repr, answers))), 1, "and gets the identical answer")
        self.assertEqual(answers[0], (200, {"message": auth._RESET_LINK_SENT}))
        # Another address has its own cap.
        sent, _ = await self._ask_from(_db_with_rows(db, _user_with_email("other@example.com")), ["10.1.0.9"], "other@example.com")
        self.assertEqual(sent, 1)

    async def test_the_cap_holds_without_the_shared_table(self):
        auth._login_attempts.clear()
        auth._capped_attempts.clear()
        db = _db(_user())
        db.loginattempt.count = AsyncMock(side_effect=RuntimeError("no table"))
        sent, answers = await self._ask_from(db, [f"10.2.0.{n}" for n in range(1, 5)], fresh_instances=False)
        self.assertEqual(sent, 3)
        self.assertEqual(len(set(map(repr, answers))), 1)

    async def test_the_cap_lasts_15_minutes(self):
        auth._login_attempts.clear()
        auth._capped_attempts.clear()
        db = _db(_user())
        await self._ask_from(db, ["10.3.0.1", "10.3.0.2", "10.3.0.3"])
        for row in db.loginattempt.rows:
            row["createdAt"] -= timedelta(minutes=14)
        sent, _ = await self._ask_from(db, ["10.3.0.4"])
        self.assertEqual(sent, 0, "14 minutes later it still holds")
        for row in db.loginattempt.rows:
            row["createdAt"] -= timedelta(minutes=2)
        sent, _ = await self._ask_from(db, ["10.3.0.5"])
        self.assertEqual(sent, 1, "16 minutes later it has lifted")

    async def test_reset_is_limited_per_ip(self):
        db = _db(_user())
        auth._login_attempts.clear()
        for _ in range(auth._LOGIN_MAX_ATTEMPTS):
            r = await _reset(db, "not-a-token", reset_limits=False)
            self.assertEqual(r.status_code, 400)
        r = await _reset(db, "not-a-token", reset_limits=False)
        self.assertEqual(r.status_code, 429)
        r = await _reset(db, "not-a-token", ip="10.0.0.2", reset_limits=False)
        self.assertEqual(r.status_code, 400, "another address has its own count")

    async def test_resets_do_not_use_up_logins(self):
        user = _user()
        db = _db(user)
        # Login on the in-memory count, the one forgot/reset share with it.
        db.loginattempt.count = AsyncMock(side_effect=RuntimeError("no table"))
        auth._login_attempts.clear()
        for _ in range(auth._LOGIN_MAX_ATTEMPTS):
            await _reset(db, "not-a-token", reset_limits=False)
        with patch("app.services.account_mail.send_password_reset_email", AsyncMock()):
            for _ in range(auth._LOGIN_MAX_ATTEMPTS):
                await _call(db, "POST", "/api/auth/forgot-password", json={"email": EMAIL}, reset_limits=False)
        r = await _call(db, "POST", "/api/auth/login", json={"email": EMAIL, "password": OLD}, reset_limits=False)
        self.assertEqual(r.status_code, 200, r.text)


def _user_with_email(email):
    user = _user()
    user.id, user.email = "u2", email
    return user


def _db_with_rows(shared, user):
    """Another account on the same login_attempts table."""
    db = _db(user)
    db.loginattempt = shared.loginattempt
    return db


if __name__ == "__main__":
    unittest.main()
