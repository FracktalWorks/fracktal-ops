"""POST /api/auth/password: change your own password (launch, 2026-12-23).

Nobody could change their own password. Through the real routes; only the
users table is faked.
"""

import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import auth  # noqa: E402
from main import app  # noqa: E402

OLD = "old-password-1"
NEW = "new-password-2"


def _user(role):
    return SimpleNamespace(
        id="u1", name="Asha", email="asha@example.com", phone=None, company=None, role=role,
        passwordHash=auth.get_password_hash(OLD), createdAt=datetime(2026, 1, 1),
        totpSecret=None, totpEnabledAt=None, totpLastStep=None, totpFailedCount=0, totpLockedUntil=None,
    )


def _db(user):
    db = MagicMock()
    db.user.find_unique = AsyncMock(return_value=user)

    async def update(where, data):
        for k, v in data.items():
            setattr(user, k, v)
        return user

    db.user.update = AsyncMock(side_effect=update)
    db.activitylog.create = AsyncMock()
    return db


async def _call(db, method, path, *, token=None, json=None):
    auth._login_attempts.clear()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with patch("app.api.routes.auth.db", db):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            return await c.request(method, path, headers=headers, json=json)


class ChangePassword(unittest.IsolatedAsyncioTestCase):
    async def test_staff_and_customers_change_it_and_old_sessions_end(self):
        for role in ("customer", "internal"):
            with self.subTest(role=role):
                user = _user(role)
                db = _db(user)
                old_token = auth.issue_access_token(user.id, role, user.passwordHash)
                r = await _call(db, "POST", "/api/auth/password", token=old_token,
                                json={"currentPassword": OLD, "newPassword": NEW})
                self.assertEqual(r.status_code, 200, r.text)
                self.assertTrue(auth.verify_password(NEW, user.passwordHash))
                # The fresh login works; the session from before the change doesn't.
                self.assertEqual((await _call(db, "GET", "/api/auth/me", token=r.json()["access_token"])).status_code, 200)
                self.assertEqual((await _call(db, "GET", "/api/auth/me", token=old_token)).status_code, 401)
                self.assertEqual(db.activitylog.create.await_args.kwargs["data"]["action"], "password_changed")

    async def test_bad_requests_change_nothing(self):
        cases = [
            ({"currentPassword": "wrong-password", "newPassword": NEW}, "current password is not right"),
            ({"currentPassword": OLD, "newPassword": "short"}, "at least 8 characters"),
            ({"currentPassword": OLD, "newPassword": OLD}, "same as the current one"),
        ]
        for body, message in cases:
            with self.subTest(message=message):
                user = _user("customer")
                before = user.passwordHash
                token = auth.issue_access_token(user.id, "customer", before)
                r = await _call(_db(user), "POST", "/api/auth/password", token=token, json=body)
                self.assertEqual(r.status_code, 400, r.text)
                self.assertIn(message, r.json()["detail"])
                self.assertEqual(user.passwordHash, before)

    async def test_signing_in_is_required(self):
        r = await _call(_db(_user("customer")), "POST", "/api/auth/password",
                        json={"currentPassword": OLD, "newPassword": NEW})
        self.assertEqual(r.status_code, 401)


if __name__ == "__main__":
    unittest.main()
