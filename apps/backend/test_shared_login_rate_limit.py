"""
#527 step 5: the login rate limit holds across backend instances.

The limit lived in each Cloud Run instance's memory (5 tries a minute per IP +
email), so a scale-out or restart reset it. Attempts are now rows in
login_attempts, shared by every instance. Only the database is mocked, by a
small in-memory table with Prisma's semantics for the calls used.
"""

import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import auth  # noqa: E402
from main import app  # noqa: E402


class FakeAttempts:
    """login_attempts: create, count and delete_many with gte/lt on createdAt."""

    def __init__(self):
        self.rows = []

    async def create(self, *, data):
        self.rows.append(dict(data))
        return SimpleNamespace(**data)

    @staticmethod
    def _match(row, where):
        if "key" in where and row["key"] != where["key"]:
            return False
        created = where.get("createdAt", {})
        if "gte" in created and not row["createdAt"] >= created["gte"]:
            return False
        if "lt" in created and not row["createdAt"] < created["lt"]:
            return False
        return True

    async def count(self, *, where):
        return sum(1 for r in self.rows if self._match(r, where))

    async def delete_many(self, *, where):
        before = len(self.rows)
        self.rows = [r for r in self.rows if not self._match(r, where)]
        return before - len(self.rows)


def _db(attempts):
    db = MagicMock()
    db.user.find_unique = AsyncMock(return_value=None)  # every login: wrong email/password
    db.user.find_first = AsyncMock(return_value=None)
    db.user.find_many = AsyncMock(return_value=[])
    db.loginattempt = attempts
    return db


def _new_instance():
    """A request on a different Cloud Run instance: its memory starts empty."""
    auth._login_attempts.clear()


async def _login(db, email="target@example.com", ip="203.0.113.7"):
    transport = ASGITransport(app=app, client=(ip, 1234))
    with patch("app.api.routes.auth.db", db):
        async with AsyncClient(transport=transport, base_url="http://t") as c:
            return await c.post("/api/auth/login", json={"email": email, "password": "guess"})


class SharedLimit(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        _new_instance()
        auth._last_attempt_cleanup = None
        auth._last_fallback_alert = None
        self.addCleanup(_new_instance)

    async def test_five_tries_then_429_even_when_each_lands_on_a_new_instance(self):
        attempts = FakeAttempts()
        db = _db(attempts)
        for i in range(5):
            _new_instance()
            r = await _login(db)
            self.assertEqual(r.status_code, 401, f"attempt {i + 1}: {r.text}")
        _new_instance()
        r = await _login(db)
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["detail"], "Too many login attempts for this account. Try again in a minute.")

    async def test_other_emails_and_other_ips_have_their_own_budget(self):
        attempts = FakeAttempts()
        db = _db(attempts)
        for _ in range(5):
            await _login(db)
        self.assertEqual((await _login(db, email="someone-else@example.com")).status_code, 401)
        self.assertEqual((await _login(db, ip="198.51.100.9")).status_code, 401)
        self.assertEqual((await _login(db)).status_code, 429)

    async def test_attempts_older_than_the_window_do_not_count(self):
        attempts = FakeAttempts()
        db = _db(attempts)
        for _ in range(5):
            await _login(db)
        for row in attempts.rows:
            row["createdAt"] -= timedelta(seconds=auth._LOGIN_WINDOW_SECONDS + 1)
        _new_instance()
        self.assertEqual((await _login(db)).status_code, 401)

    async def test_the_table_never_stores_the_email_or_ip(self):
        attempts = FakeAttempts()
        await _login(_db(attempts), email="Target@Example.com", ip="203.0.113.7")
        key = attempts.rows[0]["key"]
        self.assertNotIn("target", key.lower())
        self.assertNotIn("203.0.113.7", key)
        self.assertEqual(key, auth._attempt_key("203.0.113.7", "target@example.com"))

    async def test_old_rows_are_deleted_as_the_table_is_used(self):
        attempts = FakeAttempts()
        stale = datetime.now(timezone.utc) - timedelta(hours=2)
        attempts.rows.append({"key": "old", "createdAt": stale})
        await _login(_db(attempts))
        self.assertEqual([r["key"] for r in attempts.rows if r["key"] == "old"], [])

    async def test_if_the_table_fails_the_instance_limit_still_applies(self):
        db = MagicMock()
        db.user.find_unique = AsyncMock(return_value=None)
        db.user.find_first = AsyncMock(return_value=None)
        db.user.find_many = AsyncMock(return_value=[])
        db.loginattempt.create = AsyncMock(side_effect=RuntimeError("database unavailable"))
        for _ in range(5):
            self.assertEqual((await _login(db)).status_code, 401)
        self.assertEqual((await _login(db)).status_code, 429)

    async def test_refused_attempts_write_nothing_and_the_lock_lifts_a_minute_later(self):
        attempts = FakeAttempts()
        db = _db(attempts)
        for _ in range(5):
            await _login(db)
        written = len(attempts.rows)
        for _ in range(10):  # someone keeps clicking Log in
            self.assertEqual((await _login(db)).status_code, 429)
        self.assertEqual(len(attempts.rows), written)
        self.assertEqual(sum(r["key"] == auth._attempt_key("203.0.113.7", "target@example.com") for r in attempts.rows), 5)
        for row in attempts.rows:
            row["createdAt"] -= timedelta(seconds=auth._LOGIN_WINDOW_SECONDS + 1)
        self.assertEqual((await _login(db)).status_code, 401)

    async def test_a_failed_cleanup_keeps_the_shared_count(self):
        attempts = FakeAttempts()

        async def broken_delete(**_):
            raise RuntimeError("delete timed out")

        attempts.delete_many = broken_delete
        db = _db(attempts)
        for _ in range(5):
            _new_instance()
            auth._last_attempt_cleanup = None  # cleanup runs (and fails) every time
            self.assertEqual((await _login(db)).status_code, 401)
        _new_instance()
        auth._last_attempt_cleanup = None  # and fails on the attempt over the limit too
        self.assertEqual((await _login(db)).status_code, 429)
        self.assertEqual(len(auth._login_attempts), 0, "fell back to the per-instance limit")

    async def test_a_broken_table_raises_one_error_alert_per_ten_minutes(self):
        db = MagicMock()
        db.user.find_unique = AsyncMock(return_value=None)
        db.user.find_first = AsyncMock(return_value=None)
        db.user.find_many = AsyncMock(return_value=[])
        db.loginattempt.count = AsyncMock(side_effect=RuntimeError("relation login_attempts does not exist"))
        with patch.object(auth, "logger") as log:
            for _ in range(3):
                await _login(db)
        self.assertEqual(log.error.call_count, 1)

    async def test_registration_is_limited_across_instances_too(self):
        attempts = FakeAttempts()
        db = _db(attempts)
        db.user.create = AsyncMock(side_effect=RuntimeError("not reached in this test"))
        body = {"name": "A", "email": "a@example.com", "password": "pw-123456", "confirm_password": "different"}
        transport = ASGITransport(app=app, client=("203.0.113.7", 1234))
        codes = []
        with patch("app.api.routes.auth.db", db):
            async with AsyncClient(transport=transport, base_url="http://t") as c:
                for _ in range(6):
                    _new_instance()
                    codes.append((await c.post("/api/auth/register", json=body)).status_code)
        self.assertEqual(codes[:5], [400] * 5)
        self.assertEqual(codes[5], 429)


if __name__ == "__main__":
    unittest.main()
