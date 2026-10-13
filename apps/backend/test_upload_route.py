"""
Tests for app/api/routes/upload.py after PR #178's single-slice-architecture
change (2026-09-10): the upload endpoint no longer calls slicer-service
(analyze_slicer removed), moved from POST to PUT, and now always persists
UploadedFile with geometry fields null / analysisStatus "pending" — geometry
is populated later, once, at /pricing/calculate time with the customer's
real config. None of this had HTTP-level test coverage before or after the
change; added because the route METHOD itself changed (a real breaking
change for any caller still POSTing) and because "geometry is always null
now" is exactly the kind of contract a future edit could silently break
back to the old conditional-on-analysis_result shape.
"""
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient

from main import app


# Route tests, not rate-limit tests: the compute limiter is shared process
# state, so a fast suite making >20 /calculate calls a minute from one test
# client 429s. Switched off for this module only (the limiter itself is
# covered by test_compute_rate_limit.py).
_rate_limit_patch = None


def setUpModule():
    global _rate_limit_patch
    from unittest.mock import patch as _patch
    _rate_limit_patch = _patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=_no_rate_limit)
    _rate_limit_patch.start()


def tearDownModule():
    if _rate_limit_patch:
        _rate_limit_patch.stop()


async def _no_rate_limit(self, request):
    return None


class TestUploadRoute(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_post_to_old_route_no_longer_works(self):
        """
        The route moved from POST to PUT in this PR -- any caller still
        POSTing (a stale frontend build, an external integration) must get
        a real 405, not a silent 404 that looks like a routing typo.
        """
        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            res = await client.post("/api/files/upload", files={"files": ("a.stl", b"data", "application/octet-stream")})
        self.assertEqual(res.status_code, 405)

    async def test_put_upload_persists_null_geometry_and_pending_status(self):
        record = MagicMock(id="uploaded-1")
        with patch("app.api.routes.upload.storage_service") as mock_storage, \
             patch("app.api.routes.upload.db") as mock_db:

            mock_storage.store_deduped.return_value = (True, "quote/" + "cd" * 32 + ".stl", None)
            mock_db.uploadedfile.create = AsyncMock(return_value=record)
            mock_db.uploadedfile.find_first = AsyncMock(return_value=None)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.put(
                    "/api/files/upload",
                    files={"files": ("part.stl", b"fake-stl-bytes", "application/octet-stream")},
                )

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body["files"]), 1)
        file_result = body["files"][0]
        self.assertEqual(file_result["uploadedFileId"], "uploaded-1")
        # No slicer call is made anymore -- there must be no "analysis" key
        # at all (it was removed, not just nulled).
        self.assertNotIn("analysis", file_result)
        self.assertNotIn("analysisError", file_result)

        create_kwargs = mock_db.uploadedfile.create.call_args.kwargs["data"]
        self.assertIsNone(create_kwargs["volumeMm3"])
        self.assertIsNone(create_kwargs["surfaceAreaMm2"])
        self.assertIsNone(create_kwargs["isManifold"])
        self.assertEqual(create_kwargs["analysisStatus"], "pending")

    async def test_repeated_file_returns_the_shared_content_addressed_key(self):
        """
        Same bytes uploaded twice (measured in prod: 56 distinct files, 360
        uploads): one stored object under quote/<sha256><ext>, one shared
        fileUrl -- but still one UploadedFile row per upload. Runs against a
        REAL StorageService on a temp dir, and reads the file back through
        GET /api/files/<key> to prove a slash-containing key round-trips.
        """
        import hashlib
        import shutil
        import tempfile
        from app.services import storage_service as ss
        from app.services.storage_service import StorageService

        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        storage = StorageService(upload_dir=tmp, backend="local")
        content = b"solid repeated-part"
        expected_key = f"quote/{hashlib.sha256(content).hexdigest()}.stl"
        ids = iter(["row-1", "row-2"])

        with patch("app.api.routes.upload.storage_service", storage), \
             patch("app.api.routes.upload.db") as mock_db, \
             patch.object(ss._LocalProvider, "put", autospec=True, side_effect=ss._LocalProvider.put) as put:
            mock_db.uploadedfile.create = AsyncMock(side_effect=lambda **kw: MagicMock(id=next(ids)))
            mock_db.uploadedfile.find_first = AsyncMock(return_value=None)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                first = await client.put("/api/files/upload", files={"files": ("Part.STL", content, "application/octet-stream")})
                second = await client.put("/api/files/upload", files={"files": ("copy-of-part.stl", content, "application/octet-stream")})

        f1, f2 = first.json()["files"][0], second.json()["files"][0]
        self.assertEqual(f1["stored_name"], expected_key)
        self.assertEqual(f2["stored_name"], expected_key)
        from app.services.file_links import canonical_file_url, sign_file_url
        self.assertEqual(canonical_file_url(f1["url"]), canonical_file_url(f2["url"]))
        self.assertTrue(canonical_file_url(f1["url"]).endswith(f"/api/files/{expected_key}"), f1["url"])
        self.assertIn("sig=", f1["url"], "the upload response must carry a signed link")
        self.assertEqual(put.call_count, 1, "second identical upload must not write again")
        # Two distinct DB rows are returned for the two uploads, but they share the fileUrl
        self.assertNotEqual(f1["uploadedFileId"], f2["uploadedFileId"])
        self.assertEqual(f1["original_name"], "Part.STL")
        self.assertEqual(f2["original_name"], "copy-of-part.stl")
        self.assertEqual(mock_db.uploadedfile.create.await_count, 2)
        for call in mock_db.uploadedfile.create.call_args_list:
            self.assertTrue(call.kwargs["data"]["fileUrl"].endswith(expected_key))

        with patch("app.api.routes.upload.storage_service", storage):
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.get(f1["url"].split("testserver", 1)[1])
                bare = await client.get(sign_file_url(f"/api/files/{expected_key.split('/')[1]}"))
                unsigned = await client.get(f"/api/files/{expected_key}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, content)
        # The frontend rebuilds URLs from the last path segment only; that must resolve too.
        self.assertEqual(bare.status_code, 200)
        self.assertEqual(bare.content, content)
        self.assertEqual(unsigned.status_code, 403)

    async def test_get_file_rejects_path_traversal(self):
        import shutil
        import tempfile
        from app.services.storage_service import StorageService

        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        storage = StorageService(upload_dir=tmp, backend="local")
        with patch("app.api.routes.upload.storage_service", storage):
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.get("/api/files/quote/%2e%2e/%2e%2e/secret.txt")
        self.assertIn(res.status_code, (400, 403, 404))  # never 200

    async def test_rejects_disallowed_extension(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            res = await client.put(
                "/api/files/upload",
                files={"files": ("virus.exe", b"data", "application/octet-stream")},
            )
        # upload_files() re-raises HTTPException as-is (only bare Exceptions
        # get wrapped into a 500) -- a bad extension surfaces as a real 400.
        self.assertEqual(res.status_code, 400)
        self.assertIn("not allowed", res.json()["detail"])

    async def test_upload_does_not_run_dfm(self):
        """#326: DFM runs once, at /pricing/calculate with the chosen
        material -- never at upload, where it had no material and its result
        was never used."""
        record = MagicMock(id="uploaded-2")
        with patch("app.api.routes.upload.storage_service") as mock_storage, \
             patch("app.api.routes.upload.db") as mock_db, \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=AsyncMock()) as dfm:

            mock_storage.store_deduped.return_value = (True, "quote/" + "cd" * 32 + ".stl", None)
            mock_db.uploadedfile.create = AsyncMock(return_value=record)
            mock_db.uploadedfile.find_first = AsyncMock(return_value=None)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.put(
                    "/api/files/upload",
                    files={"files": ("part.stl", b"fake-stl-bytes", "application/octet-stream")},
                )

        self.assertEqual(res.status_code, 200)
        dfm.assert_not_awaited()
        file_result = res.json()["files"][0]
        self.assertIsNone(file_result["dfm"])
        self.assertIsNone(file_result["dfmError"])
        self.assertEqual(file_result["uploadedFileId"], "uploaded-2")

if __name__ == "__main__":
    unittest.main()
