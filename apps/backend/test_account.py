"""
Customer accounts (2026-10-29): saved addresses and profile (/api/account),
forgot/reset password and email confirmation (/api/auth).

Ordering needs an account now, so an account must never be a dead end: a
forgotten password is recovered by email, a reset link works once, and a
confirmation link only confirms the address it was sent to. Checkout fills
itself from the saved profile and addresses, so the default-address rules
are what decide what a returning customer sees.
"""

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
from httpx import ASGITransport, AsyncClient

from main import app
from app.api.routes.auth import ALGORITHM, SECRET_KEY, get_current_user, get_password_hash
from app.services.account_tokens import email_verification_tokens, password_reset_tokens

ME = {"id": "user-1", "role": "customer", "email": "asha@example.com", "name": "Asha"}


def user(**fields):
    base = dict(id="user-1", name="Asha", email="asha@example.com", phone=None, company=None,
                role="customer", passwordHash=get_password_hash("old-password"), emailVerifiedAt=None)
    base.update(fields)
    return SimpleNamespace(**base)


def address(**fields):
    base = dict(id="a1", userId="user-1", label=None, line1="12 MG Road", line2=None, city="Bengaluru",
                state="Karnataka", pincode="560001", country="India", isDefault=False,
                updatedAt=datetime.now(timezone.utc))
    base.update(fields)
    return SimpleNamespace(**base)


ADDRESS_BODY = {"line1": "12 MG Road", "city": "Bengaluru", "state": "Karnataka", "pincode": "560001"}


async def call(method, url, **kwargs):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        return await client.request(method, url, **kwargs)


def fake_db():
    """A db whose tx() yields itself, so writes inside a transaction are visible."""
    db = MagicMock()
    db.tx.return_value.__aenter__ = AsyncMock(return_value=db)
    db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
    return db


class ResetLinks(unittest.TestCase):
    def test_a_reset_link_works_once(self):
        account = user()
        token = password_reset_tokens.issue(account)
        self.assertTrue(password_reset_tokens.verify(token, account))
        account.passwordHash = get_password_hash("new-password")
        self.assertFalse(password_reset_tokens.verify(token, account), "a used link must stop working")

    def test_a_reset_link_expires_after_an_hour(self):
        account = user()
        token = password_reset_tokens.issue(account, now=datetime.now(timezone.utc) - timedelta(hours=2))
        self.assertFalse(password_reset_tokens.verify(token, account))

    def test_a_confirmation_link_only_confirms_the_address_it_was_sent_to(self):
        account = user()
        token = email_verification_tokens.issue(account)
        self.assertTrue(email_verification_tokens.verify(token, account))
        account.email = "someone-else@example.com"
        self.assertFalse(email_verification_tokens.verify(token, account))

    def test_one_kind_of_link_is_never_accepted_as_another(self):
        account = user()
        reset = password_reset_tokens.issue(account)
        self.assertFalse(email_verification_tokens.verify(reset, account))
        self.assertIsNone(email_verification_tokens.user_id(reset))
        # ...nor as a login: the login decoder expects no audience.
        with self.assertRaises(jwt.InvalidAudienceError):
            jwt.decode(reset, SECRET_KEY, algorithms=[ALGORITHM])


class ForgotAndResetPassword(unittest.IsolatedAsyncioTestCase):
    async def test_forgot_password_says_the_same_whether_or_not_the_account_exists(self):
        sent = AsyncMock(return_value=True)
        answers = []
        for found in (user(), None):
            with patch("app.api.routes.auth.find_user_by_email", AsyncMock(return_value=found)), \
                 patch("app.services.account_mail.send_password_reset_email", sent), \
                 patch("app.api.routes.auth._check_login_rate_limit"):
                res = await call("POST", "/api/auth/forgot-password", json={"email": "asha@example.com"})
            answers.append((res.status_code, res.json()))
        self.assertEqual(answers[0], answers[1])
        sent.assert_awaited_once()

    async def test_reset_sets_the_password_confirms_the_email_and_logs_in(self):
        account = user()
        token = password_reset_tokens.issue(account)
        db = MagicMock()
        db.user.find_unique = AsyncMock(return_value=account)
        db.user.update = AsyncMock(return_value=account)
        with patch("app.api.routes.auth.db", db), patch("app.api.routes.auth._check_login_rate_limit"):
            res = await call("POST", "/api/auth/reset-password", json={"token": token, "password": "a-new-password"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()["access_token"])
        data = db.user.update.await_args.kwargs["data"]
        self.assertNotEqual(data["passwordHash"], account.passwordHash)
        self.assertIsNotNone(data["emailVerifiedAt"])

    async def test_the_token_after_a_reset_carries_the_new_password(self):
        # #527: a reset ends every older session. The token it hands back must
        # carry the new password's fingerprint, or it would end too.
        from app.api.routes.auth import password_fingerprint
        account = user()
        token = password_reset_tokens.issue(account)
        db = MagicMock()
        db.user.find_unique = AsyncMock(return_value=account)
        db.user.update = AsyncMock(side_effect=lambda where, data: user(passwordHash=data["passwordHash"]))
        with patch("app.api.routes.auth.db", db), patch("app.api.routes.auth._check_login_rate_limit"):
            res = await call("POST", "/api/auth/reset-password", json={"token": token, "password": "a-new-password"})
        self.assertEqual(res.status_code, 200, res.text)
        new_hash = db.user.update.await_args.kwargs["data"]["passwordHash"]
        claims = jwt.decode(res.json()["access_token"], SECRET_KEY, algorithms=[ALGORITHM])
        self.assertEqual(claims["pwv"], password_fingerprint(new_hash))

    async def test_the_session_after_a_reset_lasts_as_long_as_a_login_for_that_role(self):
        # #527: staff sessions are short. A reset must not hand a staff
        # member a customer-length token.
        from app.api.routes.auth import access_token_lifetime
        for role in ("customer", "internal", "admin"):
            with self.subTest(role=role):
                account = user(role=role)
                token = password_reset_tokens.issue(account)
                db = MagicMock()
                db.user.find_unique = AsyncMock(return_value=account)
                db.user.update = AsyncMock(return_value=account)
                with patch("app.api.routes.auth.db", db), patch("app.api.routes.auth._check_login_rate_limit"):
                    res = await call("POST", "/api/auth/reset-password", json={"token": token, "password": "a-new-password"})
                self.assertEqual(res.status_code, 200, res.text)
                claims = jwt.decode(res.json()["access_token"], SECRET_KEY, algorithms=[ALGORITHM])
                lifetime = claims["exp"] - claims["iat"]
                self.assertAlmostEqual(lifetime, access_token_lifetime(role).total_seconds(), delta=2)

    async def test_a_used_or_forged_link_is_refused(self):
        account = user()
        db = MagicMock()
        db.user.find_unique = AsyncMock(return_value=account)
        db.user.update = AsyncMock()
        stale = password_reset_tokens.issue(user(passwordHash=get_password_hash("older")))
        with patch("app.api.routes.auth.db", db), patch("app.api.routes.auth._check_login_rate_limit"):
            for token in (stale, "not-a-token"):
                res = await call("POST", "/api/auth/reset-password", json={"token": token, "password": "a-new-password"})
                self.assertEqual(res.status_code, 400, res.text)
                self.assertIn("expired or was already used", res.json()["detail"])
        db.user.update.assert_not_awaited()

    async def test_a_short_password_is_refused(self):
        with patch("app.api.routes.auth._check_login_rate_limit"):
            res = await call("POST", "/api/auth/reset-password", json={"token": "x", "password": "short"})
        self.assertEqual(res.status_code, 400)


class VerifyEmail(unittest.IsolatedAsyncioTestCase):
    async def test_the_link_confirms_the_email(self):
        account = user()
        db = MagicMock()
        db.user.find_unique = AsyncMock(return_value=account)
        db.user.update = AsyncMock()
        with patch("app.api.routes.auth.db", db):
            res = await call("POST", "/api/auth/verify-email", json={"token": email_verification_tokens.issue(account)})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIsNotNone(db.user.update.await_args.kwargs["data"]["emailVerifiedAt"])


class Addresses(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        app.dependency_overrides[get_current_user] = lambda: ME
        self.addCleanup(app.dependency_overrides.pop, get_current_user, None)
        self.db = fake_db()
        patcher = patch("app.api.routes.account.db", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_the_first_address_becomes_the_default(self):
        self.db.address.count = AsyncMock(return_value=0)
        self.db.address.update_many = AsyncMock()
        self.db.address.create = AsyncMock(return_value=address(isDefault=True))
        res = await call("POST", "/api/account/addresses", json=ADDRESS_BODY)
        self.assertEqual(res.status_code, 201, res.text)
        self.assertTrue(self.db.address.create.await_args.kwargs["data"]["isDefault"])
        self.assertEqual(self.db.address.create.await_args.kwargs["data"]["userId"], "user-1")

    async def test_a_new_default_replaces_the_old_one(self):
        self.db.address.count = AsyncMock(return_value=2)
        self.db.address.update_many = AsyncMock()
        self.db.address.create = AsyncMock(return_value=address(id="a3", isDefault=True))
        res = await call("POST", "/api/account/addresses", json={**ADDRESS_BODY, "isDefault": True})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(self.db.address.update_many.await_args.kwargs,
                         {"where": {"userId": "user-1", "isDefault": True}, "data": {"isDefault": False}})

    async def test_a_second_address_is_not_the_default_unless_asked(self):
        self.db.address.count = AsyncMock(return_value=1)
        self.db.address.update_many = AsyncMock()
        self.db.address.create = AsyncMock(return_value=address(id="a2"))
        await call("POST", "/api/account/addresses", json=ADDRESS_BODY)
        self.assertFalse(self.db.address.create.await_args.kwargs["data"]["isDefault"])
        self.db.address.update_many.assert_not_awaited()

    async def test_a_bad_pincode_or_missing_street_is_refused(self):
        for bad in ({"pincode": "56001"}, {"pincode": "060001"}, {"line1": ""}):
            res = await call("POST", "/api/account/addresses", json={**ADDRESS_BODY, **bad})
            self.assertEqual(res.status_code, 422, bad)

    async def test_someone_elses_address_is_not_found(self):
        self.db.address.find_first = AsyncMock(return_value=None)
        for method, url in (("PUT", "/api/account/addresses/a9"), ("DELETE", "/api/account/addresses/a9"),
                            ("POST", "/api/account/addresses/a9/default")):
            res = await call(method, url, json=ADDRESS_BODY if method == "PUT" else None)
            self.assertEqual(res.status_code, 404, (method, res.text))
        self.assertEqual(self.db.address.find_first.await_args.kwargs["where"], {"id": "a9", "userId": "user-1"})

    async def test_deleting_the_default_makes_the_newest_one_default(self):
        self.db.address.find_first = AsyncMock(side_effect=[address(id="a1", isDefault=True), address(id="a2")])
        self.db.address.delete = AsyncMock()
        self.db.address.update = AsyncMock()
        res = await call("DELETE", "/api/account/addresses/a1")
        self.assertEqual(res.status_code, 200, res.text)
        self.db.address.update.assert_awaited_once_with(where={"id": "a2"}, data={"isDefault": True})


class Profile(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        app.dependency_overrides[get_current_user] = lambda: ME
        self.addCleanup(app.dependency_overrides.pop, get_current_user, None)

    async def test_the_account_lists_details_confirmation_and_default_address_first(self):
        db = fake_db()
        db.user.find_unique = AsyncMock(return_value=user(phone="98765", emailVerifiedAt=datetime.now(timezone.utc)))
        db.address.find_many = AsyncMock(return_value=[address(isDefault=True), address(id="a2")])
        with patch("app.api.routes.account.db", db):
            res = await call("GET", "/api/account")
        body = res.json()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(body["emailVerified"])
        self.assertEqual(body["phone"], "98765")
        self.assertEqual([a["id"] for a in body["addresses"]], ["a1", "a2"])
        self.assertEqual(db.address.find_many.await_args.kwargs["order"], [{"isDefault": "desc"}, {"updatedAt": "desc"}])

    async def test_changing_the_password_needs_the_current_one(self):
        db = fake_db()
        db.user.find_unique = AsyncMock(return_value=user())
        db.user.update = AsyncMock(side_effect=lambda where, data: user(**data))
        with patch("app.api.routes.account.db", db):
            wrong = await call("POST", "/api/account/password", json={"currentPassword": "nope", "newPassword": "a-new-password"})
            right = await call("POST", "/api/account/password", json={"currentPassword": "old-password", "newPassword": "a-new-password"})
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(right.status_code, 200, right.text)
        db.user.update.assert_awaited_once()

    async def test_a_password_change_hands_back_a_token_for_the_new_password(self):
        # The change ends every older session, the one making it too (#527):
        # the reply carries a token fingerprinted with the new password.
        from app.api.routes.auth import password_fingerprint
        db = fake_db()
        db.user.find_unique = AsyncMock(return_value=user())
        db.user.update = AsyncMock(side_effect=lambda where, data: user(**data))
        with patch("app.api.routes.account.db", db):
            res = await call("POST", "/api/account/password", json={"currentPassword": "old-password", "newPassword": "a-new-password"})
        self.assertEqual(res.status_code, 200, res.text)
        new_hash = db.user.update.await_args.kwargs["data"]["passwordHash"]
        claims = jwt.decode(res.json()["access_token"], SECRET_KEY, algorithms=[ALGORITHM])
        self.assertEqual(claims["sub"], "user-1")
        self.assertEqual(claims["role"], "customer")
        self.assertEqual(claims["pwv"], password_fingerprint(new_hash))
        self.assertNotEqual(claims["pwv"], password_fingerprint(user().passwordHash))


class EmailCase(unittest.IsolatedAsyncioTestCase):
    async def test_login_finds_an_account_whatever_case_the_email_is_typed_in(self):
        from app.api.routes.auth import find_user_by_email
        db = MagicMock()
        db.user.find_unique = AsyncMock(return_value=None)
        db.user.find_first = AsyncMock(return_value=user())
        with patch("app.api.routes.auth.db", db):
            found = await find_user_by_email("  Asha@Example.COM ")
        self.assertEqual(found.id, "user-1")
        self.assertEqual(db.user.find_first.await_args.kwargs["where"],
                         {"email": {"equals": "asha@example.com", "mode": "insensitive"}})

    async def test_register_refuses_a_case_variant_of_an_existing_email(self):
        with patch("app.api.routes.auth.find_user_by_email", AsyncMock(return_value=user())), \
             patch("app.api.routes.auth._check_login_rate_limit"):
            res = await call("POST", "/api/auth/register", json={
                "name": "A", "email": "ASHA@example.com", "password": "a-long-password",
                "confirm_password": "a-long-password"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("already registered", res.json()["detail"])


if __name__ == "__main__":
    unittest.main()
