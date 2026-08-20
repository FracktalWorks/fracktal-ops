"""
Regression test for the login rate limiter added to app/api/routes/auth.py
2026-08-20 (Task 5) -- /login, /internal/login, and /admin/login had no
rate limiting or lockout at all; a brute-forced staff/admin account
directly controls pricing config.

Verifies the actual HTTP behavior through the real FastAPI routes (only
`db.user.find_unique` is mocked, always returning None so every attempt
looks like "invalid credentials" -- the point is the limiter fires
regardless of whether credentials are right or wrong).
"""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient, ASGITransport

from main import app


class TestLoginRateLimit(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # The limiter's state is a module-level dict keyed on (client ip,
        # email). Use a unique email per test so tests in this run (and
        # any other process activity hitting these routes) don't share a
        # bucket and produce order-dependent results.
        self.email = f"ratelimit_{uuid.uuid4()}@example.com"
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_login_returns_429_after_max_attempts(self):
        with patch("app.api.routes.auth.db") as mock_db:
            mock_db.user.find_unique = AsyncMock(return_value=None)  # always "invalid credentials"

            statuses = []
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                for _ in range(6):
                    res = await client.post(
                        "/api/auth/login",
                        json={"email": self.email, "password": "wrong-password"},
                    )
                    statuses.append(res.status_code)

        # First 5 attempts reach the real (mocked) credential check and
        # fail normally with 401 -- unchanged behavior. The 6th must be
        # rejected by the rate limiter itself with 429, proving the
        # limiter actually engages rather than being wired but permissive.
        self.assertEqual(statuses[:5], [401] * 5, f"unexpected status sequence: {statuses}")
        self.assertEqual(statuses[5], 429, f"6th attempt should be rate-limited, got sequence: {statuses}")

    async def test_internal_login_is_also_rate_limited(self):
        with patch("app.api.routes.auth.db") as mock_db:
            mock_db.user.find_unique = AsyncMock(return_value=None)

            statuses = []
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                for _ in range(6):
                    res = await client.post(
                        "/api/auth/internal/login",
                        json={"email": self.email, "password": "wrong-password"},
                    )
                    statuses.append(res.status_code)

        self.assertEqual(statuses[5], 429, f"unexpected status sequence: {statuses}")

    async def test_admin_login_is_also_rate_limited(self):
        with patch("app.api.routes.auth.db") as mock_db:
            mock_db.user.find_unique = AsyncMock(return_value=None)

            statuses = []
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                for _ in range(6):
                    res = await client.post(
                        "/api/auth/admin/login",
                        json={"email": self.email, "password": "wrong-password"},
                    )
                    statuses.append(res.status_code)

        self.assertEqual(statuses[5], 429, f"unexpected status sequence: {statuses}")

    async def test_different_email_gets_its_own_budget(self):
        """A second, unrelated email from the same test client must not be
        blocked by the first email's exhausted budget -- proves the key is
        (ip, email), not IP alone."""
        other_email = f"ratelimit_other_{uuid.uuid4()}@example.com"
        with patch("app.api.routes.auth.db") as mock_db:
            mock_db.user.find_unique = AsyncMock(return_value=None)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                for _ in range(5):
                    await client.post("/api/auth/login", json={"email": self.email, "password": "x"})
                # This email's budget is now exhausted.
                blocked = await client.post("/api/auth/login", json={"email": self.email, "password": "x"})
                self.assertEqual(blocked.status_code, 429)

                # A different email must still get a normal 401, not 429.
                fresh = await client.post("/api/auth/login", json={"email": other_email, "password": "x"})
                self.assertEqual(fresh.status_code, 401)


class TestRegisterStillWorksAfterHelperExtraction(unittest.IsolatedAsyncioTestCase):
    """register() was refactored to call the new create_user_account()
    helper (shared with customer.py's optional create-password-at-checkout,
    Task 6) instead of hashing/creating/minting a token inline. This is a
    plain regression check that the extraction didn't change register()'s
    own behavior."""

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_register_creates_user_and_returns_token(self):
        email = f"newuser_{uuid.uuid4()}@example.com"
        new_user = MagicMock(id="new-id", name="New User", email=email, company=None)

        with patch("app.api.routes.auth.db") as mock_db:
            mock_db.user.find_unique = AsyncMock(return_value=None)
            mock_db.user.create = AsyncMock(return_value=new_user)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/auth/register",
                    json={
                        "name": "New User",
                        "email": email,
                        "password": "a-strong-password",
                        "confirm_password": "a-strong-password",
                    },
                )

        self.assertEqual(res.status_code, 201, res.text)
        data = res.json()
        self.assertIn("access_token", data)
        self.assertTrue(data["access_token"])
        self.assertEqual(data["user"]["email"], email)
        mock_db.user.create.assert_awaited_once()
        created_data = mock_db.user.create.call_args.kwargs["data"]
        self.assertEqual(created_data["role"], "customer")
        self.assertIn("passwordHash", created_data)
        self.assertNotEqual(created_data["passwordHash"], "a-strong-password")


if __name__ == "__main__":
    unittest.main()
