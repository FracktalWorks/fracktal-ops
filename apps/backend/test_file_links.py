"""Signed, expiring file links (services/file_links.py + SignedFileUrlMiddleware).

Before: GET /api/files/<key> served any file to anyone holding the link,
forever. Now a link needs a backend-minted exp+sig (or a staff session), and
every JSON response signs the links it carries. No DB, no network.
"""
import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import FastAPI  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.core.signed_file_urls import SignedFileUrlMiddleware  # noqa: E402
from app.services import file_links as fl  # noqa: E402
from app.services.storage_service import StorageService  # noqa: E402

KEY = "quote/" + "ab" * 32 + ".stl"
URL = f"https://api.example/api/files/{KEY}"
NOW = 1_800_000_000


def _query(url: str) -> dict:
    from urllib.parse import parse_qs, urlsplit
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


class SigningTests(unittest.TestCase):
    def test_a_signed_link_verifies_until_it_expires(self):
        q = _query(fl.sign_file_url(URL, now=NOW))
        self.assertTrue(fl.verify(KEY, q["exp"], q["sig"], now=NOW + 60))
        self.assertFalse(fl.verify(KEY, q["exp"], q["sig"], now=NOW + fl.TTL_SECONDS + 1))

    def test_a_signature_is_bound_to_its_file_and_expiry(self):
        q = _query(fl.sign_file_url(URL, now=NOW))
        other = "quote/" + "cd" * 32 + ".stl"
        self.assertFalse(fl.verify(other, q["exp"], q["sig"], now=NOW))
        self.assertFalse(fl.verify(KEY, str(int(q["exp"]) + 3600), q["sig"], now=NOW))
        self.assertFalse(fl.verify(KEY, q["exp"], "0" * 32, now=NOW))
        self.assertFalse(fl.verify(KEY, None, None, now=NOW))
        self.assertFalse(fl.verify(KEY, "soon", q["sig"], now=NOW))

    def test_resigning_replaces_an_old_signature(self):
        old = fl.sign_file_url(URL, now=NOW)
        new = fl.sign_file_url(old, now=NOW + 100)
        self.assertEqual(new.count("sig="), 1)
        self.assertEqual(fl.canonical_file_url(new), URL)

    def test_canonical_form_drops_signature_and_leaves_other_values_alone(self):
        self.assertEqual(fl.canonical_file_url(fl.sign_file_url(URL)), URL)
        self.assertEqual(fl.canonical_file_url("uuid-of-a-row"), "uuid-of-a-row")
        self.assertIsNone(fl.canonical_file_url(None))

    def test_request_models_store_the_plain_link(self):
        from app.api.routes.projects import ProjectItemCreate
        from app.api.routes.quotes import QuoteLineItemCreate

        signed = fl.sign_file_url(URL)
        self.assertEqual(ProjectItemCreate(fileName="a.stl", fileUrl=signed).fileUrl, URL)
        self.assertEqual(QuoteLineItemCreate(folderPath=signed, quantity=1).folderPath, URL)

    def test_download_name_is_the_customers_and_is_sanitised(self):
        h = fl.content_disposition("C:\\parts\\Bracket v2.stl", "abc.stl")
        self.assertIn('filename="Bracket v2.stl"', h)
        self.assertIn("filename*=UTF-8''Bracket%20v2.stl", h)
        self.assertIn('filename="abc.stl"', fl.content_disposition(None, "abc.stl"))
        self.assertNotIn("\r", fl.content_disposition('evil"\r\nX-Header: 1.stl', "abc.stl"))


class JsonSigningTests(unittest.TestCase):
    def test_signs_absolute_and_relative_links(self):
        body = ('{"a":"%s","b":"/api/files/%s","n":1}' % (URL, KEY)).encode()
        out = fl.sign_links_in_json(body, now=NOW).decode()
        self.assertEqual(out.count("sig="), 2)
        import json
        doc = json.loads(out)
        for link in (doc["a"], doc["b"]):
            q = _query(link)
            self.assertTrue(fl.verify(KEY, q["exp"], q["sig"], now=NOW))

    def test_a_stale_signature_in_stored_data_is_replaced(self):
        stale = fl.sign_file_url(URL, now=NOW - 10 * fl.TTL_SECONDS)
        out = fl.sign_links_in_json(('{"u":"%s"}' % stale).encode(), now=NOW).decode()
        self.assertEqual(out.count("sig="), 1)
        import json
        q = _query(json.loads(out)["u"])
        self.assertTrue(fl.verify(KEY, q["exp"], q["sig"], now=NOW))

    def test_api_routes_and_bodies_without_links_are_untouched(self):
        body = b'{"next":"/api/files/upload","r":"/api/files/rotate-and-save"}'
        self.assertEqual(fl.sign_links_in_json(body), body)
        plain = b'{"price": 120.5}'
        self.assertIs(fl.sign_links_in_json(plain), plain)


class MiddlewareAndRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_middleware_signs_json_and_fixes_content_length(self):
        app = FastAPI()
        app.add_middleware(SignedFileUrlMiddleware)

        @app.get("/thing")
        async def thing():
            return {"fileUrl": URL}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            res = await c.get("/thing")
        self.assertEqual(res.status_code, 200)
        self.assertIn("sig=", res.json()["fileUrl"])
        self.assertEqual(int(res.headers["content-length"]), len(res.content))

    async def test_error_responses_are_not_signed(self):
        # A 422 echoes the rejected input; signing it would mint a valid
        # link for any key a caller types into a request.
        from pydantic import BaseModel

        app = FastAPI()
        app.add_middleware(SignedFileUrlMiddleware)

        class Body(BaseModel):
            quantity: int

        @app.post("/thing")
        async def thing(body: Body):
            return {"ok": True}

        @app.get("/missing")
        async def missing():
            from fastapi import HTTPException
            raise HTTPException(404, detail={"fileUrl": URL})

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            invalid = await c.post("/thing", json={"quantity": "/api/files/quote/x.stl"})
            not_found = await c.get("/missing")
        self.assertEqual(invalid.status_code, 422)
        self.assertIn("/api/files/quote/x.stl", invalid.text)
        self.assertNotIn("sig=", invalid.text)
        self.assertEqual(not_found.status_code, 404)
        self.assertEqual(not_found.json()["detail"]["fileUrl"], URL)

    async def test_a_real_routes_422_is_not_signed(self):
        from main import app
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
            # Not an email address, so the body fails validation and the
            # 422 echoes it back.
            res = await c.post("/api/auth/login", json={"email": "/api/files/quote/x.stl", "password": "x"})
        self.assertEqual(res.status_code, 422)
        self.assertIn("/api/files/quote/x.stl", res.text)
        self.assertNotIn("sig=", res.text)

    async def _get(self, path, headers=None):
        from main import app
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
            return await c.get(path, headers=headers or {})

    def _storage_with_file(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        storage = StorageService(upload_dir=tmp, backend="local")
        os.makedirs(os.path.join(tmp, "quote"), exist_ok=True)
        with open(os.path.join(tmp, KEY), "wb") as f:
            f.write(b"solid part")
        return storage

    async def test_download_needs_a_valid_signature(self):
        storage = self._storage_with_file()
        signed = fl.sign_file_url(f"/api/files/{KEY}")
        with patch("app.api.routes.upload.storage_service", storage):
            ok = await self._get(signed + "&name=Bracket.stl")
            bare = await self._get(f"/api/files/{KEY}")
            forged = await self._get(f"/api/files/{KEY}?exp=9999999999&sig={'0' * 32}")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.content, b"solid part")
        self.assertIn('filename="Bracket.stl"', ok.headers["content-disposition"])
        self.assertEqual(bare.status_code, 403)
        self.assertEqual(forged.status_code, 403)

    async def test_staff_can_download_without_a_signature_customers_cannot(self):
        storage = self._storage_with_file()
        for role, expected in (("internal", 200), ("admin", 200), ("customer", 403)):
            with patch("app.api.routes.upload.storage_service", storage), \
                 patch("app.api.routes.upload.get_current_user_optional", AsyncMock(return_value={"role": role})):
                res = await self._get(f"/api/files/{KEY}")
            self.assertEqual(res.status_code, expected, role)

    async def test_kill_switch_serves_unsigned_links(self):
        storage = self._storage_with_file()
        with patch("app.api.routes.upload.storage_service", storage), \
             patch.object(fl, "REQUIRE_SIGNATURE", False):
            res = await self._get(f"/api/files/{KEY}")
        self.assertEqual(res.status_code, 200)


if __name__ == "__main__":
    unittest.main()
