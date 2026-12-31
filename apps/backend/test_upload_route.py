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
from fastapi import HTTPException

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

    async def _get_missing(self, path, recorded):
        """GET a file that is not in storage. `recorded`: whether the
        retention job's ActivityLog row for it exists."""
        import shutil
        import tempfile
        from app.services.file_links import sign_file_url
        from app.services.storage_service import StorageService

        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        storage = StorageService(upload_dir=tmp, backend="local")
        retention_db = MagicMock()
        retention_db.activitylog.find_first = AsyncMock(return_value=MagicMock(id="log-1") if recorded else None)
        settings_db = MagicMock()
        settings_db.appsetting.find_unique = AsyncMock(
            side_effect=lambda where: MagicMock(value="40") if where["key"] == "quote_retention_days" else None)
        settings_db.appsetting.create = AsyncMock()
        with patch("app.api.routes.upload.storage_service", storage), \
             patch("app.services.retention_service.db", retention_db), \
             patch("app.services.app_setting_store.db", settings_db), \
             patch("app.api.routes.upload.logger") as log:
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.get(sign_file_url(path))
        return res, log, retention_db, settings_db

    async def test_a_file_the_retention_job_deleted_is_a_404_that_says_why(self):
        """After the retention job deletes a file, the quote line / project
        item still holds its link (the foreign keys are SET NULL): the
        download says what happened, with a code the frontend keys on."""
        name = f"{'a' * 64}.stl"
        res, log, retention_db, settings_db = await self._get_missing(f"/api/files/quote/{name}", recorded=True)

        self.assertEqual(res.status_code, 404)
        detail = res.json()["detail"]
        self.assertEqual(detail["code"], "deleted_by_retention")
        self.assertIn("deleted under our retention policy", detail["message"])
        self.assertIn("40 days after the last quote", detail["message"])   # the admin's setting
        self.assertIn("21 days after delivery", detail["message"])         # no row: the default
        # Looked up by the file's content name, exactly as the job records it.
        where = retention_db.activitylog.find_first.await_args.kwargs["where"]
        self.assertEqual(where["action"], "file_deleted_retention")
        self.assertEqual(where["details"]["equals"].data, {"contentName": name})
        settings_db.appsetting.create.assert_not_awaited()  # a GET never seeds settings
        log.error.assert_not_called()

    async def test_a_missing_file_with_no_retention_record_is_not_called_policy(self):
        # A real data-loss incident must not read as "policy": plain 404 + ERROR (Sentry).
        res, log, _, _ = await self._get_missing(f"/api/files/order/{'b' * 64}.stl", recorded=False)

        self.assertEqual(res.status_code, 404)
        self.assertIsInstance(res.json()["detail"], str)
        self.assertIn("File not found", res.json()["detail"])
        self.assertNotIn("retention", res.json()["detail"])
        log.error.assert_called_once()
        self.assertIn("no retention deletion is recorded", log.error.call_args.args[0])

    async def test_a_missing_non_customer_key_keeps_the_plain_404(self):
        res, log, retention_db, _ = await self._get_missing("/api/files/legacy-flat-name.stl", recorded=True)
        self.assertEqual(res.status_code, 404)
        self.assertNotIn("retention", res.json()["detail"])
        retention_db.activitylog.find_first.assert_not_awaited()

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

    async def test_same_bytes_same_filename_reuses_uploaded_file_record(self):
        """
        Case A: Same bytes, same original filename.
        Repeated upload reuses the existing UploadedFile metadata record rather than
        creating redundant equivalent rows.
        """
        import hashlib
        import tempfile
        import shutil
        from app.services.storage_service import StorageService

        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        storage = StorageService(upload_dir=tmp, backend="local")
        content = b"identical model bytes"

        stored_rows = []

        async def fake_find_first(where=None, **kw):
            url = where.get("fileUrl") if where else None
            name = where.get("originalName") if where else None
            for r in stored_rows:
                r_url = getattr(r, "fileUrl", "")
                r_name = getattr(r, "originalName", "")
                url_match = False
                if isinstance(url, dict) and "endswith" in url:
                    url_match = r_url.endswith(url["endswith"])
                elif url:
                    url_match = (r_url == url)
                if url_match and r_name == name:
                    return r
            return None

        async def fake_create(data=None, **kw):
            row = MagicMock(id=f"row-{len(stored_rows)+1}", **data)
            stored_rows.append(row)
            return row

        mock_db = MagicMock()
        mock_db.uploadedfile.find_first = AsyncMock(side_effect=fake_find_first)
        mock_db.uploadedfile.create = AsyncMock(side_effect=fake_create)

        with patch("app.api.routes.upload.storage_service", storage), \
             patch("app.api.routes.upload.db", mock_db):
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res1 = await client.put("/api/files/upload", files={"files": ("part.stl", content, "application/octet-stream")})
                res2 = await client.put("/api/files/upload", files={"files": ("part.stl", content, "application/octet-stream")})

        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res2.status_code, 200)
        f1 = res1.json()["files"][0]
        f2 = res2.json()["files"][0]

        # Same uploadedFileId reused!
        self.assertEqual(f1["uploadedFileId"], "row-1")
        self.assertEqual(f2["uploadedFileId"], "row-1")
        self.assertEqual(f1["original_name"], "part.stl")
        self.assertEqual(f2["original_name"], "part.stl")
        # create was called only once across both uploads
        self.assertEqual(mock_db.uploadedfile.create.await_count, 1)

    async def test_same_bytes_different_filename_preserves_filename_isolation(self):
        """
        Case B: Same bytes, different original filename.
        Customer B's upload must NOT reuse Customer A's row with Customer A's originalName,
        preserving filename isolation.
        """
        import tempfile
        import shutil
        from app.services.storage_service import StorageService

        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        storage = StorageService(upload_dir=tmp, backend="local")
        content = b"shared geometry bytes"

        stored_rows = []

        async def fake_find_first(where=None, **kw):
            url = where.get("fileUrl") if where else None
            name = where.get("originalName") if where else None
            for r in stored_rows:
                r_url = getattr(r, "fileUrl", "")
                r_name = getattr(r, "originalName", "")
                url_match = False
                if isinstance(url, dict) and "endswith" in url:
                    url_match = r_url.endswith(url["endswith"])
                elif url:
                    url_match = (r_url == url)
                if url_match and r_name == name:
                    return r
            return None

        async def fake_create(data=None, **kw):
            row = MagicMock(id=f"row-{len(stored_rows)+1}", **data)
            stored_rows.append(row)
            return row

        mock_db = MagicMock()
        mock_db.uploadedfile.find_first = AsyncMock(side_effect=fake_find_first)
        mock_db.uploadedfile.create = AsyncMock(side_effect=fake_create)

        with patch("app.api.routes.upload.storage_service", storage), \
             patch("app.api.routes.upload.db", mock_db):
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res_a = await client.put("/api/files/upload", files={"files": ("customer_a_part.stl", content, "application/octet-stream")})
                res_b = await client.put("/api/files/upload", files={"files": ("secret_project_b.stl", content, "application/octet-stream")})

        self.assertEqual(res_a.status_code, 200)
        self.assertEqual(res_b.status_code, 200)
        fa = res_a.json()["files"][0]
        fb = res_b.json()["files"][0]

        # Distinct metadata rows created for distinct filenames
        self.assertNotEqual(fa["uploadedFileId"], fb["uploadedFileId"])
        self.assertEqual(fa["original_name"], "customer_a_part.stl")
        self.assertEqual(fb["original_name"], "secret_project_b.stl")
        self.assertEqual(mock_db.uploadedfile.create.await_count, 2)

    async def test_same_geometry_hash_with_legacy_storage_key_does_not_merge(self):
        """
        Case C: Same geometry hash, different storage keys.
        A legacy row with a flat UUID key sharing geometryHash must NOT be merged with a
        new quote/<sha> content-addressed key.
        """
        from app.api.routes.upload import persist_uploaded_file_metadata

        content_hash = "abc" * 21 + "a"
        mock_db = MagicMock()
        mock_db.uploadedfile.find_first = AsyncMock(return_value=None)
        mock_db.uploadedfile.create = AsyncMock(return_value=MagicMock(id="new-row-1"))

        new_url = f"https://api.example.com/api/files/quote/{content_hash}.stl"
        file_id = await persist_uploaded_file_metadata(
            mock_db,
            original_name="bracket.stl",
            file_url=new_url,
            file_size_bytes=1000,
            file_type=".stl",
            geometry_hash=content_hash,
            stored_key=f"quote/{content_hash}.stl",
        )

        self.assertEqual(file_id, "new-row-1")
        mock_db.uploadedfile.create.assert_awaited_once()

    async def test_persist_uploaded_file_metadata_handles_concurrency_race(self):
        """
        Case E: Concurrent uploads race on create; retry recovers existing row cleanly.
        """
        from app.api.routes.upload import persist_uploaded_file_metadata

        existing_row = MagicMock(id="row-winner")
        mock_db = MagicMock()
        # No row by URL, none by key suffix; create loses the race; the retry finds the winner.
        mock_db.uploadedfile.find_first = AsyncMock(side_effect=[None, None, existing_row])
        mock_db.uploadedfile.create = AsyncMock(side_effect=RuntimeError("Unique constraint violation"))

        file_id = await persist_uploaded_file_metadata(
            mock_db,
            original_name="part.stl",
            file_url="https://api.example.com/api/files/quote/123.stl",
            file_size_bytes=500,
            file_type=".stl",
            geometry_hash="123",
            stored_key="quote/123.stl",
        )

        self.assertEqual(file_id, "row-winner")
        mock_db.uploadedfile.create.assert_awaited_once()

    async def test_a_reused_row_is_aged_from_today_for_retention(self):
        """Reusing an old UploadedFile row must reset its retention clock:
        the cleanup job ages files by uploadedAt, and a 40-day-old row reused
        today would otherwise have its file deleted mid-configuration."""
        from datetime import datetime, timedelta, timezone
        from app.api.routes.upload import persist_uploaded_file_metadata

        old_row = MagicMock(id="row-old", fileUrl="https://api.example.com/api/files/quote/123.stl",
                            uploadedAt=datetime.now(timezone.utc) - timedelta(days=40))
        mock_db = MagicMock()
        mock_db.uploadedfile.find_first = AsyncMock(return_value=old_row)
        mock_db.uploadedfile.update = AsyncMock()
        mock_db.uploadedfile.create = AsyncMock()

        file_id = await persist_uploaded_file_metadata(
            mock_db, original_name="part.stl", file_url=old_row.fileUrl, file_size_bytes=500,
            file_type=".stl", geometry_hash="123", stored_key="quote/123.stl",
        )

        self.assertEqual(file_id, "row-old")
        mock_db.uploadedfile.create.assert_not_awaited()
        data = mock_db.uploadedfile.update.call_args.kwargs["data"]
        self.assertLess(datetime.now(timezone.utc) - data["uploadedAt"], timedelta(minutes=1))
        self.assertIsNone(data["retentionCheckedAt"])

    async def test_upload_exceeding_size_limit_returns_friendly_413(self):
        """A file over the upload limit must be rejected with 413 and a clear, friendly error."""
        from app.api.core.upload_limits import FILE_TOO_LARGE_MESSAGE
        with patch("app.api.routes.upload.read_upload_capped", side_effect=HTTPException(status_code=413, detail=FILE_TOO_LARGE_MESSAGE)):
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.put(
                    "/api/files/upload",
                    files={"files": ("huge_model.stl", b"huge-bytes", "application/octet-stream")},
                )
        self.assertEqual(res.status_code, 413)
        self.assertEqual(res.json()["detail"], FILE_TOO_LARGE_MESSAGE)

    async def test_multi_file_upload_enforces_limit_per_file_not_combined_content_length(self):
        """A combined Content-Length header > 50MB must not reject files that are each <= 50MB."""
        with patch("app.api.routes.upload.storage_service.store_deduped", return_value=(True, "quote/abc.stl", None)):
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.put(
                    "/api/files/upload",
                    headers={"content-length": "60000000"},
                    files=[
                        ("files", ("part1.stl", b"solid p1\nendsolid p1\n", "application/octet-stream")),
                        ("files", ("part2.stl", b"solid p2\nendsolid p2\n", "application/octet-stream")),
                    ],
                )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["files"]), 2)

    async def test_upload_exceeding_total_content_length_cap_returns_413(self):
        """A combined Content-Length header over MAX_FILE_SIZE * 10 must be rejected with HTTP 413."""
        from app.api.routes.upload import MAX_FILE_SIZE
        over_cap = str(MAX_FILE_SIZE * 10 + 1)
        with patch("app.api.routes.upload.storage_service.store_deduped") as mock_store:
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.put(
                    "/api/files/upload",
                    headers={"content-length": over_cap},
                    files={"files": ("part1.stl", b"solid p1\nendsolid p1\n", "application/octet-stream")},
                )
        self.assertEqual(res.status_code, 413)
        self.assertIn("Total upload request exceeds the maximum allowed size", res.json()["detail"])
        mock_store.assert_not_called()


if __name__ == "__main__":
    unittest.main()

