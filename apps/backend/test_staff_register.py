"""
#497: an admin creating a teammate at POST /api/auth/staff/register.

The response used to carry an access_token for the NEW account, so whoever
made or read the request held a working login for someone else. It also
required a phone number the dashboard never uses. These tests go through the
real FastAPI route; only the database and the logged-in user are mocked.
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient

from app.api.routes.auth import get_current_user
from main import app

BODY = {
    "name": "New Teammate",
    "email": "teammate@example.com",
    "password": "a-long-password",
    "confirm_password": "a-long-password",
    "role": "internal",
}


def _mock_db():
    db = MagicMock()
    db.user.find_unique = AsyncMock(return_value=None)
    db.user.find_first = AsyncMock(return_value=None)
    db.user.find_many = AsyncMock(return_value=[])
    db.user.create = AsyncMock(side_effect=lambda data: SimpleNamespace(
        id="new-1", name=data["name"], email=data["email"], phone=data["phone"], role=data["role"]))
    return db


class TestStaffRegister(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")

    async def asyncTearDown(self):
        app.dependency_overrides.pop(get_current_user, None)
        await self.client.aclose()

    def _as(self, role):
        app.dependency_overrides[get_current_user] = lambda: {"id": "acting-1", "role": role}

    async def test_the_response_carries_no_login_for_the_new_account(self):
        self._as("admin")
        db = _mock_db()
        with patch("app.api.routes.auth.db", db):
            res = await self.client.post("/api/auth/staff/register", json=BODY)

        self.assertEqual(res.status_code, 201, res.text)
        data = res.json()
        self.assertNotIn("access_token", data)
        self.assertNotIn("token_type", data)
        self.assertEqual(data["user"]["email"], "teammate@example.com")
        self.assertEqual(data["user"]["role"], "internal")

    async def test_phone_is_optional(self):
        self._as("admin")
        db = _mock_db()
        with patch("app.api.routes.auth.db", db):
            res = await self.client.post("/api/auth/staff/register", json=BODY)

        self.assertEqual(res.status_code, 201, res.text)
        self.assertIsNone(db.user.create.await_args.kwargs["data"]["phone"])

    async def test_a_blank_phone_is_stored_as_none(self):
        self._as("admin")
        db = _mock_db()
        with patch("app.api.routes.auth.db", db):
            res = await self.client.post("/api/auth/staff/register", json={**BODY, "phone": ""})

        self.assertEqual(res.status_code, 201, res.text)
        self.assertIsNone(db.user.create.await_args.kwargs["data"]["phone"])

    async def test_internal_staff_cannot_create_accounts(self):
        self._as("internal")
        db = _mock_db()
        with patch("app.api.routes.auth.db", db):
            res = await self.client.post("/api/auth/staff/register", json=BODY)

        self.assertEqual(res.status_code, 403)
        db.user.create.assert_not_called()

    async def test_no_login_is_rejected(self):
        db = _mock_db()
        with patch("app.api.routes.auth.db", db):
            res = await self.client.post("/api/auth/staff/register", json=BODY)

        self.assertEqual(res.status_code, 401)
        db.user.create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
