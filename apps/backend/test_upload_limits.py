"""The upload limit is 30 MB everywhere (Metorite 1569).

Cloud Run over HTTP/1 refuses a request body over 32 MiB before the app sees
it, so the old 50 MB limit was never true: a 40 MB file got Google's own 413
while every screen promised 50 MB. These tests hold each route that takes a
file to exactly 30,000,000 bytes, check the message, and check that the
frontend's copy of the limit (apps/frontend/src/lib/uploadLimits.ts) agrees.
"""
import os
import pathlib
import re
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from main import app  # noqa: E402
from app.api.core.upload_limits import (  # noqa: E402
    FILE_TOO_LARGE_MESSAGE,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_MB,
    MAX_UPLOAD_MB_TEXT,
    MAX_FILES_PER_UPLOAD,
    CONTACT_EMAIL,
    _format_mb,
    MULTIPART_OVERHEAD_BYTES,
    read_upload_capped,
)

CLOUD_RUN_HTTP1_BODY_LIMIT = 32 * 1024 * 1024
FRONTEND_LIB = pathlib.Path(__file__).resolve().parent.parent / "frontend" / "src" / "lib"
FRONTEND_LIMITS = FRONTEND_LIB / "uploadLimits.ts"
FRONTEND_CONTACT = FRONTEND_LIB / "contact.ts"

AT_LIMIT = b"\0" * MAX_UPLOAD_BYTES
OVER_LIMIT = b"\0" * (MAX_UPLOAD_BYTES + 1)

_rate_limit_patch = None


async def _no_rate_limit(self, request):
    return None


def setUpModule():
    # Route tests, not rate-limit tests (see test_upload_route.py).
    global _rate_limit_patch
    _rate_limit_patch = patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=_no_rate_limit)
    _rate_limit_patch.start()


def tearDownModule():
    if _rate_limit_patch:
        _rate_limit_patch.stop()


class TheLimit(unittest.TestCase):
    def test_is_30_mb_decimal(self):
        self.assertEqual(MAX_UPLOAD_BYTES, 30_000_000)
        self.assertEqual(MAX_UPLOAD_MB, 30)
        self.assertEqual(MAX_UPLOAD_MB_TEXT, "30")

    def test_mb_prints_like_a_js_number(self):
        # What `${n / 1_000_000}` gives in the browser for the same byte counts.
        for n_bytes, js in ((30_000_000, "30"), (30_500_000, "30.5"), (12_345_678, "12.345678"), (1_000_001, "1.000001")):
            self.assertEqual(_format_mb(n_bytes / 1_000_000), js)

    def test_a_full_request_fits_under_cloud_runs_body_limit(self):
        # The header check lets max + overhead through; that must still be a
        # request Cloud Run accepts, or the app's own message never shows.
        self.assertLess(MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD_BYTES, CLOUD_RUN_HTTP1_BODY_LIMIT)

    def test_the_upload_route_uses_the_shared_file_count(self):
        from app.api.routes import upload
        self.assertEqual(MAX_FILES_PER_UPLOAD, 50)
        self.assertIs(upload.MAX_FILES_PER_UPLOAD, MAX_FILES_PER_UPLOAD)

    def test_the_message_names_the_limit(self):
        self.assertIn("30 MB", FILE_TOO_LARGE_MESSAGE)
        self.assertEqual(CONTACT_EMAIL, "3dprint@fracktal.in")
        self.assertTrue(FILE_TOO_LARGE_MESSAGE.endswith("email us at 3dprint@fracktal.in."))
        self.assertNotIn("50", FILE_TOO_LARGE_MESSAGE)

    def test_the_frontend_uses_the_same_limits_and_message(self):
        src = FRONTEND_LIMITS.read_text(encoding="utf-8")
        m = re.search(r"export const MAX_UPLOAD_BYTES = ([\d_]+);", src)
        self.assertIsNotNone(m, f"MAX_UPLOAD_BYTES not found in {FRONTEND_LIMITS}")
        self.assertEqual(int(m.group(1).replace("_", "")), MAX_UPLOAD_BYTES)

        m = re.search(r"export const MAX_FILES_PER_UPLOAD = ([\d_]+);", src)
        self.assertIsNotNone(m, f"MAX_FILES_PER_UPLOAD not found in {FRONTEND_LIMITS}")
        self.assertEqual(int(m.group(1).replace("_", "")), MAX_FILES_PER_UPLOAD)

        # MB from bytes with the same arithmetic on both sides (see _format_mb).
        self.assertRegex(src, r"export const MAX_UPLOAD_MB = MAX_UPLOAD_BYTES / 1_000_000;")

        self.assertIn("import { CONTACT_EMAIL } from '@/lib/contact';", src)
        m = re.search(r"export const CONTACT_EMAIL = '([^']*)';", FRONTEND_CONTACT.read_text(encoding="utf-8"))
        self.assertIsNotNone(m, f"CONTACT_EMAIL not found in {FRONTEND_CONTACT}")
        self.assertEqual(m.group(1), CONTACT_EMAIL)

        m = re.search(r"export const FILE_TOO_LARGE_MESSAGE =\s*`([^`]*)`", src)
        self.assertIsNotNone(m, f"FILE_TOO_LARGE_MESSAGE not found in {FRONTEND_LIMITS}")
        frontend = m.group(1).replace("${MAX_UPLOAD_MB}", MAX_UPLOAD_MB_TEXT).replace("${CONTACT_EMAIL}", CONTACT_EMAIL)
        self.assertNotIn("${", frontend)
        self.assertEqual(frontend, FILE_TOO_LARGE_MESSAGE)

    def test_the_frontend_shows_the_same_large_file_message(self):
        """A part at the auto-price limit (Metorite 1588): the part card
        matches the server's words to route it to our team."""
        from app.api.core.upload_limits import LARGE_FILE_MESSAGE
        self.assertEqual(
            LARGE_FILE_MESSAGE,
            "This file is large, so our team will price it and get back to you shortly.",
        )
        src = FRONTEND_LIMITS.read_text(encoding="utf-8")
        m = re.search(r"export const LARGE_FILE_MESSAGE = '([^']*)';", src)
        self.assertIsNotNone(m, f"LARGE_FILE_MESSAGE not found in {FRONTEND_LIMITS}")
        self.assertEqual(m.group(1), LARGE_FILE_MESSAGE)

    def test_the_frontend_never_hardcodes_the_auto_price_limit(self):
        """The backend's GET /upload/config says it (autoPriceMaxBytes)."""
        src = FRONTEND_LIMITS.read_text(encoding="utf-8")
        self.assertNotRegex(src, r"autoPriceMaxBytes:\s*50")
        self.assertRegex(src, r"autoPriceMaxBytes: FORWARD_MAX_BYTES \+ 1,")


class _Stream:
    def __init__(self, data: bytes):
        self._data, self._pos = data, 0

    async def read(self, n: int) -> bytes:
        chunk = self._data[self._pos: self._pos + n]
        self._pos += len(chunk)
        return chunk


class ReadUploadCapped(unittest.IsolatedAsyncioTestCase):
    async def test_a_content_length_with_multipart_framing_is_not_refused(self):
        # Content-Length counts the whole multipart body, so a file of exactly
        # the limit always arrives with a header a little over it.
        data = await read_upload_capped(_Stream(AT_LIMIT[:10]), 10, "too big", str(10 + 500))
        self.assertEqual(len(data), 10)

    async def test_a_content_length_far_over_is_refused_before_reading(self):
        stream = MagicMock()
        stream.read = AsyncMock()
        with self.assertRaises(Exception) as e:
            await read_upload_capped(stream, 10, "too big", str(10 + MULTIPART_OVERHEAD_BYTES + 1))
        self.assertEqual((e.exception.status_code, e.exception.detail), (413, "too big"))
        stream.read.assert_not_awaited()


class _RouteCase(unittest.IsolatedAsyncioTestCase):
    async def _send(self, method: str, url: str, content: bytes, **kw):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.request(
                method, url, files={kw.pop("field", "file"): ("part.stl", content, "application/octet-stream")}, **kw
            )

    def assertTooLarge(self, res):
        self.assertEqual(res.status_code, 413, res.text)
        self.assertEqual(res.json()["detail"], FILE_TOO_LARGE_MESSAGE)


class UploadRoute(_RouteCase):
    async def _upload(self, content: bytes):
        record = MagicMock(id="uploaded-1")
        with patch("app.api.routes.upload.storage_service") as storage, \
             patch("app.api.routes.upload.db") as db:
            storage.store_deduped.return_value = (True, "quote/" + "ab" * 32 + ".stl", None)
            db.uploadedfile.find_first = AsyncMock(return_value=None)
            db.uploadedfile.create = AsyncMock(return_value=record)
            res = await self._send("PUT", "/api/files/upload", content, field="files")
        return res, storage

    async def test_one_byte_over_the_limit_is_413_with_the_message(self):
        res, storage = await self._upload(OVER_LIMIT)
        self.assertTooLarge(res)
        storage.store_deduped.assert_not_called()

    async def test_exactly_the_limit_is_accepted(self):
        res, storage = await self._upload(AT_LIMIT)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["files"][0]["size"], MAX_UPLOAD_BYTES)
        storage.store_deduped.assert_called_once()

    async def test_a_storage_413_gets_the_same_message(self):
        with patch("app.api.routes.upload.storage_service") as storage:
            storage.store_deduped.return_value = (False, None, "413 Payload too large")
            res = await self._send("PUT", "/api/files/upload", b"solid x", field="files")
        self.assertTooLarge(res)


class DfmRoute(_RouteCase):
    async def _analyze(self, content: bytes):
        with patch("app.api.routes.dfm.analyze_with_dfm_engine", new=AsyncMock(return_value={"score": 100})) as analyze, \
             patch("app.core.mesh_limits.check_mesh_complexity_preload"):
            res = await self._send("POST", "/api/dfm/analyze", content)
        return res, analyze

    async def test_one_byte_over_the_limit_is_413_with_the_message(self):
        res, analyze = await self._analyze(OVER_LIMIT)
        self.assertTooLarge(res)
        analyze.assert_not_awaited()

    async def test_exactly_the_limit_is_accepted(self):
        res, analyze = await self._analyze(AT_LIMIT)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(len(analyze.await_args.args[0]), MAX_UPLOAD_BYTES)

    async def test_the_engines_own_413_gets_the_same_message(self):
        from app.services.dfm_engine import DfmComplexityNotice
        notice = DfmComplexityNotice(FILE_TOO_LARGE_MESSAGE, triangle_count=0, limit=MAX_UPLOAD_BYTES, code="FILE_TOO_LARGE")
        with patch("app.api.routes.dfm.analyze_with_dfm_engine", new=AsyncMock(side_effect=notice)), \
             patch("app.core.mesh_limits.check_mesh_complexity_preload"):
            res = await self._send("POST", "/api/dfm/analyze", b"solid x")
        self.assertTooLarge(res)


class SlicerRoute(_RouteCase):
    async def _analyze(self, content: bytes):
        cached = {"geometry": {"volumeMm3": 1.0}, "slicer": {"printTimeSeconds": 1.0}}
        with patch("app.api.routes.slicer.slice_cache.lookup", new=AsyncMock(return_value=cached)) as lookup:
            res = await self._send("POST", "/api/slicer/analyze", content)
        return res, lookup

    async def test_one_byte_over_the_limit_is_413_with_the_message(self):
        res, lookup = await self._analyze(OVER_LIMIT)
        self.assertTooLarge(res)
        lookup.assert_not_awaited()

    async def test_exactly_the_limit_is_accepted(self):
        res, lookup = await self._analyze(AT_LIMIT)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()["cached"])
        lookup.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
