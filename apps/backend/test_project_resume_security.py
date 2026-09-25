"""Guest session resume-by-email (#209, review of #250): a resume link must
only ever reach the address already on the project, a project must never be
claimed at request time, resume tokens must not work as login tokens, links
work once, and one inbox can't be flooded. Mocked DB/email, no network."""
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

import jwt  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

import app.api.routes.projects as projects  # noqa: E402
from app.api.routes.auth import ALGORITHM, SECRET_KEY  # noqa: E402
from main import app  # noqa: E402

PID = "11111111-1111-1111-1111-111111111111"
GENERIC = "If this project can be resumed by email, a link has been sent."


def project(email=None):
    p = MagicMock()
    p.id = PID
    p.customerEmail = email
    return p


class ResumeLinkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        projects._resume_attempts.clear()
        self.sent = AsyncMock()
        self._patches = [
            patch("app.services.email.send_email_async", self.sent),
            patch("app.services.email_identity.support_identity", AsyncMock(return_value=("a@x", "Fracktal", None))),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()

    async def _request(self, mock_db, email):
        with patch("app.api.routes.projects.db", mock_db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.post(f"/api/projects/{PID}/resume-link", json={"email": email})

    def _db(self, proj):
        db = MagicMock()
        db.project.find_unique = AsyncMock(return_value=proj)
        db.project.update = AsyncMock()
        return db

    async def test_non_owner_address_gets_nothing_and_same_response(self):
        db = self._db(project("owner@example.com"))
        r = await self._request(db, "attacker@example.com")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["message"], GENERIC)
        self.sent.assert_not_awaited()
        db.project.update.assert_not_awaited()

    async def test_owner_address_gets_link_case_insensitively(self):
        db = self._db(project("Owner@Example.com"))
        r = await self._request(db, "owner@example.COM")
        self.assertEqual(r.json()["message"], GENERIC)
        self.sent.assert_awaited_once()
        self.assertEqual(self.sent.await_args.kwargs["to"], "owner@example.com")
        token = self.sent.await_args.kwargs["body"].split("token=")[1].split()[0]
        claims = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], audience="project-resume")
        self.assertEqual(claims["sub"], PID)

    async def test_unknown_project_is_indistinguishable(self):
        r = await self._request(self._db(None), "someone@example.com")
        self.assertEqual((r.status_code, r.json()["message"]), (200, GENERIC))
        self.sent.assert_not_awaited()

    async def test_unowned_project_is_not_claimed_at_request_time(self):
        db = self._db(project(None))
        await self._request(db, "guest@example.com")
        self.sent.assert_awaited_once()
        for call in db.project.update.await_args_list:
            self.assertNotIn("customerEmail", call.kwargs["data"], "email must only attach on redemption")

    async def test_one_inbox_cannot_be_flooded_across_projects(self):
        db = self._db(project(None))
        codes = []
        with patch("app.api.routes.projects.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                for i in range(6):
                    pid = f"{i:08d}-1111-1111-1111-111111111111"
                    codes.append((await c.post(f"/api/projects/{pid}/resume-link", json={"email": "victim@example.com"})).status_code)
        self.assertEqual(codes[:5], [200] * 5)
        self.assertEqual(codes[5], 429)

    async def test_errors_do_not_leak_internals(self):
        db = self._db(project("owner@example.com"))
        self.sent.side_effect = RuntimeError("smtp password=hunter2 rejected")
        r = await self._request(db, "owner@example.com")
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("hunter2", r.text)


class ResumeRedeemTests(unittest.IsolatedAsyncioTestCase):
    def _token(self, **over):
        claims = {"sub": PID, "email": "guest@example.com", "scope": "resume", "nonce": "n1", "aud": "project-resume"}
        claims.update(over)
        return jwt.encode({k: v for k, v in claims.items() if v is not None}, SECRET_KEY, algorithm=ALGORITHM)

    async def _redeem(self, db, token):
        with patch("app.api.routes.projects.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.post("/api/projects/resume", json={"token": token})

    async def test_token_without_resume_audience_is_rejected(self):
        db = MagicMock()
        db.project.update_many = AsyncMock(return_value=1)
        r = await self._redeem(db, self._token(aud=None))
        self.assertEqual(r.status_code, 400)
        db.project.update_many.assert_not_awaited()

    async def test_link_works_once_and_attaches_email_only_then(self):
        proj = project(None)
        proj.model_dump = lambda **_: {"id": PID}
        db = MagicMock()
        db.project.update_many = AsyncMock(side_effect=[1, 0])
        db.project.find_unique = AsyncMock(return_value=proj)
        db.project.update = AsyncMock(return_value=proj)
        first = await self._redeem(db, self._token())
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(db.project.update.await_args.kwargs["data"], {"customerEmail": "guest@example.com"})
        second = await self._redeem(db, self._token())
        self.assertEqual(second.status_code, 400)

    def test_resume_token_is_not_a_valid_login_token(self):
        # auth.py decodes login tokens without an audience; PyJWT then refuses
        # any token that carries one, so a resume link can't authenticate.
        with self.assertRaises(jwt.InvalidAudienceError):
            jwt.decode(self._token(), SECRET_KEY, algorithms=[ALGORITHM])


if __name__ == "__main__":
    unittest.main()
