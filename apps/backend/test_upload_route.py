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
             patch("app.api.routes.upload.db") as mock_db, \
             patch("app.api.routes.upload.analyze_with_dfm_engine", new=AsyncMock(return_value={"printability_score": 0.9})):

            mock_storage.store_file.return_value = (True, None)
            mock_db.uploadedfile.create = AsyncMock(return_value=record)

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

    async def test_dfm_failure_does_not_block_upload(self):
        """DFM is best-effort -- a failure there must not 500 the whole upload."""
        record = MagicMock(id="uploaded-2")
        with patch("app.api.routes.upload.storage_service") as mock_storage, \
             patch("app.api.routes.upload.db") as mock_db, \
             patch("app.api.routes.upload.analyze_with_dfm_engine", new=AsyncMock(side_effect=RuntimeError("dfm down"))):

            mock_storage.store_file.return_value = (True, None)
            mock_db.uploadedfile.create = AsyncMock(return_value=record)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.put(
                    "/api/files/upload",
                    files={"files": ("part.stl", b"fake-stl-bytes", "application/octet-stream")},
                )

        self.assertEqual(res.status_code, 200)
        file_result = res.json()["files"][0]
        self.assertIsNone(file_result["dfm"])
        self.assertEqual(file_result["dfmError"], "dfm down")
        self.assertEqual(file_result["uploadedFileId"], "uploaded-2")


if __name__ == "__main__":
    unittest.main()
