"""Per-project access: GET/PATCH/DELETE /api/projects/{id} serve only staff,
the logged-in owner, or a caller holding that project's access token.
Anyone else gets the same 404 as a missing project, and nothing is read out,
changed or deleted. Mocked DB, no network."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

import jwt  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import ALGORITHM, SECRET_KEY, get_current_user_optional  # noqa: E402
from app.api.routes.projects import _issue_project_token  # noqa: E402
from main import app  # noqa: E402

PID = "11111111-1111-1111-1111-111111111111"
OTHER_PID = "22222222-2222-2222-2222-222222222222"
OWNER_ID = "33333333-3333-3333-3333-333333333333"


def project(user_id=None):
    return SimpleNamespace(id=PID, userId=user_id, name="Project Kestrel", customerEmail=None, items=[])


def mock_db(proj):
    db = MagicMock()
    db.project.find_unique = AsyncMock(return_value=proj)
    db.project.update = AsyncMock(return_value=proj)
    db.project.delete = AsyncMock(return_value=proj)
    db.project.create = AsyncMock(return_value=proj)
    return db


class ProjectAccessTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)

    def _as(self, user):
        app.dependency_overrides[get_current_user_optional] = lambda: user

    async def _call(self, db, method, headers=None, **kw):
        with patch("app.api.routes.projects.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.request(method, f"/api/projects/{PID}", headers=headers or {}, **kw)

    # ── refused ─────────────────────────────────────────────────────────

    async def test_id_alone_is_refused_like_a_missing_project(self):
        self._as(None)
        r = await self._call(mock_db(project()), "GET")
        self.assertEqual(r.status_code, 404)
        missing = await self._call(mock_db(None), "GET")
        self.assertEqual(r.json(), missing.json(), "must not reveal that the id exists")

    async def test_patch_without_access_changes_nothing(self):
        self._as(None)
        db = mock_db(project())
        r = await self._call(db, "PATCH", json={"status": "ordered"})
        self.assertEqual(r.status_code, 404)
        db.project.update.assert_not_awaited()

    async def test_delete_without_access_deletes_nothing(self):
        self._as(None)
        db = mock_db(project())
        r = await self._call(db, "DELETE")
        self.assertEqual(r.status_code, 404)
        db.project.delete.assert_not_awaited()

    async def test_token_for_another_project_is_refused(self):
        self._as(None)
        r = await self._call(mock_db(project()), "GET", {"X-Project-Token": _issue_project_token(OTHER_PID)})
        self.assertEqual(r.status_code, 404)

    async def test_resume_token_is_not_an_access_token(self):
        self._as(None)
        resume = jwt.encode({"sub": PID, "scope": "resume", "nonce": "n", "aud": "project-resume"}, SECRET_KEY, algorithm=ALGORITHM)
        r = await self._call(mock_db(project()), "GET", {"X-Project-Token": resume})
        self.assertEqual(r.status_code, 404)

    async def test_forged_token_is_refused(self):
        self._as(None)
        forged = jwt.encode({"sub": PID, "scope": "project", "aud": "project-access"}, "not-our-secret", algorithm=ALGORITHM)
        r = await self._call(mock_db(project()), "GET", {"X-Project-Token": forged})
        self.assertEqual(r.status_code, 404)

    async def test_another_customer_is_refused(self):
        self._as({"id": "44444444-4444-4444-4444-444444444444", "role": "customer"})
        r = await self._call(mock_db(project(user_id=OWNER_ID)), "GET")
        self.assertEqual(r.status_code, 404)

    async def test_customer_does_not_own_a_guest_project_by_being_logged_in(self):
        self._as({"id": OWNER_ID, "role": "customer"})
        r = await self._call(mock_db(project(user_id=None)), "GET")
        self.assertEqual(r.status_code, 404)

    # ── allowed ─────────────────────────────────────────────────────────

    async def test_a_customer_cannot_set_project_status(self):
        """Status is the server's: a browser setting 'ordered' after checkout
        overwrote 'needs_help' and hid flagged parts from the engineers."""
        self._as(None)
        headers = {"X-Project-Token": _issue_project_token(PID)}
        db = mock_db(project())
        self.assertEqual((await self._call(db, "PATCH", headers, json={"status": "ordered"})).status_code, 200)
        db.project.update.assert_not_awaited()

    async def test_guest_with_its_token_can_read_update_and_delete(self):
        self._as(None)
        headers = {"X-Project-Token": _issue_project_token(PID)}
        db = mock_db(project())
        self.assertEqual((await self._call(db, "GET", headers)).status_code, 200)
        self.assertEqual((await self._call(db, "PATCH", headers, json={"name": "Kestrel v2"})).status_code, 200)
        db.project.update.assert_awaited_once()
        self.assertEqual((await self._call(db, "DELETE", headers)).status_code, 200)
        db.project.delete.assert_awaited_once()

    async def test_logged_in_owner_needs_no_token(self):
        self._as({"id": OWNER_ID, "role": "customer"})
        r = await self._call(mock_db(project(user_id=OWNER_ID)), "GET")
        self.assertEqual(r.status_code, 200)

    async def test_staff_can_use_any_project(self):
        for role in ("internal", "admin"):
            self._as({"id": "55555555-5555-5555-5555-555555555555", "role": role})
            db = mock_db(project(user_id=OWNER_ID))
            self.assertEqual((await self._call(db, "GET")).status_code, 200, role)
            self.assertEqual((await self._call(db, "PATCH", json={"status": "quoted"})).status_code, 200, role)


class ProjectTokenIssueTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_returns_a_token_for_the_new_project(self):
        app.dependency_overrides[get_current_user_optional] = lambda: None
        try:
            db = mock_db(project())
            with patch("app.api.routes.projects.db", db), \
                 patch("app.api.routes.projects._dfm_lead_threshold", AsyncMock(return_value=30.0)):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                    r = await c.post("/api/projects/", json={"name": "Project Kestrel"})
        finally:
            app.dependency_overrides.pop(get_current_user_optional, None)
        self.assertEqual(r.status_code, 201, r.text)
        claims = jwt.decode(r.json()["accessToken"], SECRET_KEY, algorithms=[ALGORITHM], audience="project-access")
        self.assertEqual((claims["sub"], claims["scope"]), (PID, "project"))

    async def test_resume_returns_a_token(self):
        proj = project()
        db = MagicMock()
        db.project.update_many = AsyncMock(return_value=1)
        db.project.find_unique = AsyncMock(return_value=proj)
        db.project.update = AsyncMock(return_value=proj)
        token = jwt.encode(
            {"sub": PID, "email": "guest@example.com", "scope": "resume", "nonce": "n1", "aud": "project-resume"},
            SECRET_KEY, algorithm=ALGORITHM,
        )
        with patch("app.api.routes.projects.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/projects/resume", json={"token": token})
        self.assertEqual(r.status_code, 200, r.text)
        claims = jwt.decode(r.json()["accessToken"], SECRET_KEY, algorithms=[ALGORITHM], audience="project-access")
        self.assertEqual(claims["sub"], PID)

    def test_access_token_is_not_a_login_token(self):
        # auth.py decodes login tokens without an audience; PyJWT refuses
        # any token that carries one.
        with self.assertRaises(jwt.InvalidAudienceError):
            jwt.decode(_issue_project_token(PID), SECRET_KEY, algorithms=[ALGORITHM])


if __name__ == "__main__":
    unittest.main()
