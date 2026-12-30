"""Every password a person chooses is at least 8 characters (launch, 2026-12-23).

Registration and Add staff used to accept any length (the forms asked for 6);
change password asked for 8. One rule now: auth.check_new_password.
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


def _db():
    db = MagicMock()
    db.user.find_unique = AsyncMock(return_value=None)
    db.user.find_first = AsyncMock(return_value=None)
    db.user.find_many = AsyncMock(return_value=[])
    db.user.create = AsyncMock(side_effect=lambda data: SimpleNamespace(
        id="u-new", createdAt=datetime(2026, 12, 23), **data))
    return db


async def _post(path, body, *, staff=False):
    auth._login_attempts.clear()
    db = _db()
    if staff:
        app.dependency_overrides[auth.get_current_user] = lambda: {"id": "admin-1", "role": "admin"}
    try:
        with patch("app.api.routes.auth.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.post(path, json=body), db
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)


class PasswordRule(unittest.IsolatedAsyncioTestCase):
    async def test_registration_refuses_a_short_password(self):
        r, db = await _post("/api/auth/register", {"name": "Asha", "email": "asha@example.com",
                                                   "password": "seven77", "confirm_password": "seven77"})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("at least 8 characters", r.json()["detail"])
        db.user.create.assert_not_awaited()

    async def test_registration_accepts_eight(self):
        r, db = await _post("/api/auth/register", {"name": "Asha", "email": "asha@example.com",
                                                   "password": "eight888", "confirm_password": "eight888"})
        self.assertEqual(r.status_code, 201, r.text)
        db.user.create.assert_awaited_once()

    async def test_add_staff_refuses_a_short_password(self):
        r, db = await _post("/api/auth/staff/register", {"name": "Ravi", "email": "ravi@fracktal.in",
                                                         "password": "seven77", "confirm_password": "seven77",
                                                         "role": "internal"}, staff=True)
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("at least 8 characters", r.json()["detail"])
        db.user.create.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
