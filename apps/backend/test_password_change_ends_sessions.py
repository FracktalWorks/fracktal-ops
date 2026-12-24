"""
#527 step 2: changing a password ends every session made with the old one.

Tokens last up to 12 h (staff) or 7 days (customers), and nothing could end
one early except clearing a staff password. Every token now carries `pwv`, a
keyed fingerprint of the password hash it was issued under; get_current_user
rejects a token whose fingerprint no longer matches the account. Any password
change or reset (#468) therefore signs out every older session on its next
request, with no session table and no schema change.

These go through the real routes (POST /login, GET /me); only the database is
mocked.
"""

import ast
import os
import pathlib
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

import jwt  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import auth  # noqa: E402
from main import app  # noqa: E402

OLD_HASH = auth.get_password_hash("old-password-1")
NEW_HASH = auth.get_password_hash("new-password-2")


def _user(role="admin", password_hash=OLD_HASH):
    return SimpleNamespace(
        id="user-1", name="Asha", email="asha@example.com", phone=None, company=None,
        role=role, passwordHash=password_hash, createdAt=datetime(2026, 1, 1),
    )


def _db(user):
    db = MagicMock()
    db.user.find_unique = AsyncMock(return_value=user)
    db.user.find_many = AsyncMock(return_value=[user] if user else [])
    return db


async def _call(method, path, *, db, token=None, json=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with patch("app.api.routes.auth.db", db):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            return await c.request(method, path, headers=headers, json=json)


async def _login(user, password="old-password-1"):
    auth._login_attempts.clear()
    # Two-factor login has its own tests (test_totp_login.py).
    with patch.object(auth, "ADMIN_TOTP_REQUIRED", False):
        r = await _call("POST", "/api/auth/login", db=_db(user),
                        json={"email": user.email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


class PasswordChangeEndsSessions(unittest.IsolatedAsyncioTestCase):
    async def test_login_token_carries_the_password_fingerprint(self):
        token = await _login(_user())
        claims = jwt.decode(token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
        self.assertEqual(claims["pwv"], auth.password_fingerprint(OLD_HASH))

    async def test_token_works_until_the_password_changes(self):
        for role in ("admin", "internal", "customer"):
            token = await _login(_user(role))
            r = await _call("GET", "/api/auth/me", db=_db(_user(role)), token=token)
            self.assertEqual(r.status_code, 200, f"{role}: {r.text}")

            r = await _call("GET", "/api/auth/me", db=_db(_user(role, NEW_HASH)), token=token)
            self.assertEqual(r.status_code, 401, role)
            self.assertEqual(r.json()["detail"], "Your password was changed. Log in again.")

    async def test_a_new_login_after_the_change_works(self):
        changed = _user(password_hash=NEW_HASH)
        token = await _login(changed, password="new-password-2")
        r = await _call("GET", "/api/auth/me", db=_db(changed), token=token)
        self.assertEqual(r.status_code, 200, r.text)

    async def test_staff_routes_refuse_a_session_from_before_the_change(self):
        token = await _login(_user("admin"))
        with patch("app.api.routes.engine_settings.db") as settings_db:
            settings_db.enginesetting.find_many = AsyncMock(return_value=[])
            r = await _call("GET", "/api/internal/engine/settings", db=_db(_user("admin", NEW_HASH)), token=token)
        self.assertEqual(r.status_code, 401)

    async def test_new_accounts_get_a_fingerprinted_token(self):
        created = _user("customer")
        db = MagicMock()
        db.user.create = AsyncMock(return_value=created)
        with patch("app.api.routes.auth.db", db):
            _, token = await auth.create_user_account(name="Asha", email="asha@example.com", password="x" * 8)
        claims = jwt.decode(token, auth.SECRET_KEY, algorithms=[auth.ALGORITHM])
        stored_hash = db.user.create.await_args.kwargs["data"]["passwordHash"]
        self.assertEqual(claims["pwv"], auth.password_fingerprint(stored_hash))

    async def test_tokens_from_before_this_check_still_work_until_they_expire(self):
        legacy = auth.create_access_token({"sub": "user-1", "role": "customer"},
                                          expires_delta=auth.access_token_lifetime("customer"))
        r = await _call("GET", "/api/auth/me", db=_db(_user("customer", NEW_HASH)), token=legacy)
        self.assertEqual(r.status_code, 200, r.text)


class OnlyFingerprintedTokens(unittest.TestCase):
    """App code must issue login tokens through issue_access_token, so none
    lacks `pwv`. A direct create_access_token call (say, a new reset or SSO
    route) would hand out a session that survives a password change."""

    def test_create_access_token_is_only_called_by_issue_access_token(self):
        app_dir = pathlib.Path(__file__).parent / "app"
        offenders = []
        for path in sorted(app_dir.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name == "issue_access_token":
                    continue
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "create_access_token":
                        offenders.append(f"{path.relative_to(app_dir.parent)}:{node.lineno} in {fn.name}")
        self.assertEqual(offenders, [], "use issue_access_token(user_id, role, password_hash)")


class DisabledStaff(unittest.IsolatedAsyncioTestCase):
    async def test_a_disabled_staff_account_is_told_it_is_disabled(self):
        token = await _login(_user("internal"))
        r = await _call("GET", "/api/auth/me", db=_db(_user("internal", password_hash=None)), token=token)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["detail"], "This account is disabled.")


class Fingerprint(unittest.TestCase):
    def test_reveals_nothing_about_the_hash_and_depends_on_the_secret(self):
        fp = auth.password_fingerprint(OLD_HASH)
        self.assertEqual(len(fp), 16)
        self.assertNotIn(fp, OLD_HASH)
        self.assertNotEqual(fp, auth.password_fingerprint(NEW_HASH))
        with patch.object(auth, "SECRET_KEY", "another-secret"):
            self.assertNotEqual(auth.password_fingerprint(OLD_HASH), fp)


if __name__ == "__main__":
    unittest.main()
