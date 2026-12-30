"""Direct-to-bucket uploads up to 300 MB (Metorite 1569, phase 2a).

Covers routes/direct_upload.py (start / complete / the local chunked PUT /
config), the streaming STL check in services/stl_bbox.py, the GCS provider's
session + move + chunked read, the large-file route to manual review in
quote_calculation.py and rotate.py, and that with DIRECT_UPLOAD_ENABLED off
nothing changes. No DB, no GCS: a temp-dir local provider and fakes.
"""

import hashlib
import io
import os
import re
import struct
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from fastapi import HTTPException  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from main import app  # noqa: E402
from app.api.core import rate_limit  # noqa: E402
from app.api.core.upload_limits import FORWARD_MAX_BYTES, MAX_DIRECT_UPLOAD_BYTES  # noqa: E402
from app.services import direct_upload as du  # noqa: E402
from app.services.stl_bbox import NotAnStl, StlStreamInspector, stl_bounding_box  # noqa: E402
from app.services.storage_service import StorageService  # noqa: E402

BASE = "http://testserver"
FLAG_ON = {"DIRECT_UPLOAD_ENABLED": "true"}
FLAG_OFF = {"DIRECT_UPLOAD_ENABLED": "false"}


def binary_stl(triangles):
    """A binary STL from [(v1, v2, v3), ...]."""
    out = bytearray(b"\x00" * 80)
    out += struct.pack("<I", len(triangles))
    for tri in triangles:
        out += struct.pack("<3f", 0, 0, 1)
        for v in tri:
            out += struct.pack("<3f", *v)
        out += b"\x00\x00"
    return bytes(out)


CUBE_ISH = binary_stl([
    ((0, 0, 0), (10, 0, 0), (0, 20, 0)),
    ((0, 0, 5), (10, 20, 5), (3, 4, 30)),
    ((-2, 1, 1), (1, 1, 1), (1, 2, 1)),
])

ASCII_STL = (
    b"solid part\n"
    b" facet normal 0 0 1\n  outer loop\n"
    b"   vertex 0 0 0\n   vertex 12.5 0 0\n   vertex 0 7 0\n"
    b"  endloop\n endfacet\n"
    b" facet normal 0 0 1\n  outer loop\n"
    b"   vertex 0 0 3\n   vertex 1 1 3\n   vertex 1 -1 9\n"
    b"  endloop\n endfacet\n"
    b"endsolid part\n"
)


async def _no_rate_limit(self, request):
    return None


class _RouteBase(unittest.IsolatedAsyncioTestCase):
    """Real routes over a temp-dir local storage; DB and auth patched."""

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = StorageService(upload_dir=self.tmp.name, backend="local")
        self.user = None
        self.db = MagicMock()
        self.db.uploadedfile.find_first = AsyncMock(return_value=None)
        self.db.uploadedfile.create = AsyncMock(return_value=MagicMock(id="uf-1"))
        self.patches = [
            patch("app.api.routes.direct_upload.storage_service", self.storage),
            patch("app.api.routes.direct_upload.db", self.db),
            patch("app.api.routes.direct_upload.get_current_user_optional", new=self._user),
            patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=_no_rate_limit),
        ]
        for p in self.patches:
            p.start()
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url=BASE)

    async def asyncTearDown(self):
        await self.client.aclose()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    async def _user(self, request):
        return self.user

    async def start(self, name="part.stl", size=None, content=CUBE_ISH, **extra):
        body = {"fileName": name, "sizeBytes": size if size is not None else len(content),
                "contentType": "model/stl", **extra}
        return await self.client.post("/api/upload/direct/start", json=body)

    async def put_all(self, upload_url, content, chunk=40):
        """The browser's side: chunked PUTs with Content-Range."""
        path = upload_url.replace(BASE, "")
        total = len(content)
        last = None
        for start in range(0, total, chunk):
            part = content[start:start + chunk]
            last = await self.client.put(
                path, content=part,
                headers={"Content-Range": f"bytes {start}-{start + len(part) - 1}/{total}"},
            )
        return last

    async def upload(self, content=CUBE_ISH, name="part.stl"):
        res = await self.start(name=name, content=content)
        self.assertEqual(res.status_code, 200, res.text)
        started = res.json()
        done = await self.put_all(started["uploadUrl"], content)
        self.assertEqual(done.status_code, 200)
        return started

    async def complete(self, started, **override):
        body = {"objectKey": started["objectKey"], "sessionToken": started["sessionToken"], **override}
        return await self.client.post("/api/upload/direct/complete", json=body)


# ── Flag off ────────────────────────────────────────────────────────────────


class TestFlagOff(_RouteBase):

    async def test_config_says_disabled(self):
        with patch.dict(os.environ, FLAG_OFF):
            res = await self.client.get("/api/upload/config")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["directUploadEnabled"])

    async def test_every_direct_route_is_404(self):
        with patch.dict(os.environ, FLAG_ON):
            started = (await self.start()).json()
        with patch.dict(os.environ, FLAG_OFF):
            self.assertEqual((await self.start()).status_code, 404)
            self.assertEqual((await self.complete(started)).status_code, 404)
            local = await self.client.put(
                started["uploadUrl"].replace(BASE, ""), content=b"x",
                headers={"Content-Range": f"bytes 0-0/{len(CUBE_ISH)}"},
            )
            self.assertEqual(local.status_code, 404)

    async def test_legacy_upload_unchanged(self):
        """/api/files/upload: same storage call, same response keys."""
        with patch.dict(os.environ, FLAG_OFF), \
             patch("app.api.routes.upload.storage_service") as legacy_storage, \
             patch("app.api.routes.upload.db", self.db):
            legacy_storage.store_deduped.return_value = (True, "quote/" + "ab" * 32 + ".stl", None)
            res = await self.client.put(
                "/api/files/upload", files={"files": ("part.stl", CUBE_ISH, "application/octet-stream")}
            )
        self.assertEqual(res.status_code, 200)
        legacy_storage.store_deduped.assert_called_once()
        self.assertEqual(
            set(res.json()["files"][0]),
            {"original_name", "stored_name", "url", "size", "uploadedFileId", "geometryHash", "dfm", "dfmError"},
        )

    async def test_get_file_small_object_served_as_before_with_flag_off(self):
        with patch.dict(os.environ, FLAG_OFF), \
             patch("app.api.routes.upload.file_links.REQUIRE_SIGNATURE", False), \
             patch("app.api.routes.upload.storage_service") as legacy_storage:
            legacy_storage.resolve_readable.return_value = ("quote/" + "ab" * 32 + ".stl", len(CUBE_ISH))
            legacy_storage.get_file_content.return_value = (CUBE_ISH, None, 200)
            res = await self.client.get("/api/files/quote/" + "ab" * 32 + ".stl")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, CUBE_ISH)
        legacy_storage.get_file_content.assert_called_once()
        legacy_storage.iter_chunks.assert_not_called()

    async def test_get_file_stat_error_falls_back_to_the_old_path(self):
        with patch.dict(os.environ, FLAG_OFF), \
             patch("app.api.routes.upload.file_links.REQUIRE_SIGNATURE", False), \
             patch("app.api.routes.upload.storage_service") as legacy_storage:
            legacy_storage.resolve_readable.side_effect = RuntimeError("metadata outage")
            legacy_storage.get_file_content.return_value = (CUBE_ISH, None, 200)
            res = await self.client.get("/api/files/quote/" + "ab" * 32 + ".stl")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, CUBE_ISH)


# ── start ───────────────────────────────────────────────────────────────────


class TestStart(_RouteBase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        env = patch.dict(os.environ, FLAG_ON)
        env.start()
        self.patches.append(env)

    async def test_config_says_enabled_with_limits(self):
        body = (await self.client.get("/api/upload/config")).json()
        self.assertTrue(body["directUploadEnabled"])
        self.assertEqual(body["maxDirectUploadBytes"], 300_000_000)
        self.assertEqual(body["forwardMaxBytes"], FORWARD_MAX_BYTES)

    async def test_only_stl(self):
        res = await self.start(name="part.step")
        self.assertEqual(res.status_code, 400)

    async def test_size_cap_is_300_mb_exactly(self):
        ok = await self.start(size=300_000_000)
        self.assertEqual(ok.status_code, 200, ok.text)
        over = await self.start(size=300_000_001)
        self.assertEqual(over.status_code, 413)
        self.assertEqual(MAX_DIRECT_UPLOAD_BYTES, 300_000_000)

    async def test_zero_size_refused(self):
        self.assertEqual((await self.start(size=0)).status_code, 422)

    async def test_key_is_server_chosen(self):
        res = await self.start(name="../../order/evil.stl")
        key = res.json()["objectKey"]
        self.assertRegex(key, r"^quote/direct/[0-9a-f]{32}\.stl$")
        self.assertNotIn("evil", key)
        second = (await self.start(name="../../order/evil.stl")).json()["objectKey"]
        self.assertNotEqual(key, second)

    async def test_guest_may_start_like_legacy_upload(self):
        self.user = None
        res = await self.start()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(du.verify_token(res.json()["sessionToken"]).owner, "guest")

    async def test_session_bound_to_signed_in_user(self):
        self.user = {"id": "cust-1", "role": "customer"}
        res = await self.start()
        claims = du.verify_token(res.json()["sessionToken"])
        self.assertEqual(claims.owner, "customer:cust-1")
        self.assertEqual(claims.key, res.json()["objectKey"])

    async def test_local_provider_hands_out_a_backend_put_url(self):
        body = (await self.start()).json()
        self.assertEqual(body["provider"], "local")
        self.assertTrue(body["uploadUrl"].startswith(f"{BASE}/api/upload/direct/local/"))

    async def test_disallowed_origin_refused(self):
        res = await self.client.post(
            "/api/upload/direct/start",
            json={"fileName": "a.stl", "sizeBytes": 100},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(res.status_code, 403)


class TestStartRateLimit(unittest.IsolatedAsyncioTestCase):
    """The real limiter (not patched out): per IP for guests, per user."""

    async def asyncSetUp(self):
        rate_limit._request_counts.clear()
        self.client = AsyncClient(transport=ASGITransport(app=app), base_url=BASE)

    async def asyncTearDown(self):
        await self.client.aclose()
        rate_limit._request_counts.clear()

    async def test_start_is_rate_limited(self):
        tmp = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, FLAG_ON), \
             patch("app.api.core.rate_limit.get_config", new=AsyncMock(
                 return_value={"settings": {"rate_limit_compute_direct_upload": 2}})), \
             patch("app.api.routes.direct_upload.storage_service",
                   StorageService(upload_dir=tmp.name, backend="local")):
            codes = []
            for _ in range(3):
                res = await self.client.post(
                    "/api/upload/direct/start", json={"fileName": "a.stl", "sizeBytes": 100}
                )
                codes.append(res.status_code)
        tmp.cleanup()
        self.assertEqual(codes, [200, 200, 429])


# ── the local chunked PUT (the GCS session protocol) ───────────────────────


class TestLocalChunkedPut(_RouteBase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        env = patch.dict(os.environ, FLAG_ON)
        env.start()
        self.patches.append(env)

    async def test_308_with_range_until_complete(self):
        started = (await self.start()).json()
        path = started["uploadUrl"].replace(BASE, "")
        total = len(CUBE_ISH)
        first = await self.client.put(path, content=CUBE_ISH[:100],
                                      headers={"Content-Range": f"bytes 0-99/{total}"})
        self.assertEqual(first.status_code, 308)
        self.assertEqual(first.headers["range"], "bytes=0-99")
        status_q = await self.client.put(path, content=b"", headers={"Content-Range": f"bytes */{total}"})
        self.assertEqual(status_q.status_code, 308)
        self.assertEqual(status_q.headers["range"], "bytes=0-99")
        # A retried chunk that starts at the wrong offset gets the real one back.
        stale = await self.client.put(path, content=CUBE_ISH[:50],
                                      headers={"Content-Range": f"bytes 0-49/{total}"})
        self.assertEqual(stale.status_code, 308)
        self.assertEqual(stale.headers["range"], "bytes=0-99")
        last = await self.client.put(path, content=CUBE_ISH[100:],
                                     headers={"Content-Range": f"bytes 100-{total - 1}/{total}"})
        self.assertEqual(last.status_code, 200)
        self.assertEqual(self.storage.object_size(started["objectKey"]), total)

    async def test_total_must_match_the_declared_size(self):
        started = (await self.start()).json()
        res = await self.client.put(started["uploadUrl"].replace(BASE, ""), content=b"x" * 10,
                                    headers={"Content-Range": "bytes 0-9/999999"})
        self.assertEqual(res.status_code, 400)


# ── complete ───────────────────────────────────────────────────────────────


class TestComplete(_RouteBase):

    async def asyncSetUp(self):
        await super().asyncSetUp()
        env = patch.dict(os.environ, FLAG_ON)
        env.start()
        self.patches.append(env)

    async def test_returns_todays_upload_shape_and_content_key(self):
        started = await self.upload()
        res = await self.complete(started)
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["message"], "Files uploaded successfully")
        f = body["files"][0]
        legacy_keys = {"original_name", "stored_name", "url", "size", "uploadedFileId", "geometryHash", "dfm", "dfmError"}
        self.assertTrue(legacy_keys <= set(f))
        sha = hashlib.sha256(CUBE_ISH).hexdigest()
        self.assertEqual(f["stored_name"], f"quote/{sha}.stl")
        self.assertEqual(f["geometryHash"], sha)
        self.assertEqual(f["size"], len(CUBE_ISH))
        self.assertEqual(f["original_name"], "part.stl")
        self.assertEqual(f["uploadedFileId"], "uf-1")
        self.assertIsNone(f["dfm"])
        self.assertIn(f"/api/files/quote/{sha}.stl", f["url"])
        self.assertEqual(f["boundingBoxMm"], stl_bounding_box(CUBE_ISH))
        self.assertFalse(f["largeFile"])
        # Moved, not copied: the session object is gone.
        self.assertIsNone(self.storage.object_size(started["objectKey"]))
        self.assertEqual(self.storage.object_size(f"quote/{sha}.stl"), len(CUBE_ISH))
        # The same audit row as /api/files/upload.
        data = self.db.uploadedfile.create.call_args.kwargs["data"]
        self.assertEqual(data["geometryHash"], sha)
        self.assertEqual(data["fileSizeBytes"], len(CUBE_ISH))
        self.assertEqual(data["analysisStatus"], "pending")
        # Metorite 1588: the streaming check's box and triangle count are
        # kept, so pricing never downloads a large file to get them.
        box = stl_bounding_box(CUBE_ISH)
        self.assertEqual([data["boundingBoxX"], data["boundingBoxY"], data["boundingBoxZ"]], box)
        self.assertEqual(data["triangleCount"], 3)

    async def test_dedupe_hit_keeps_one_copy(self):
        first = (await self.complete(await self.upload())).json()["files"][0]
        started = await self.upload()
        second = (await self.complete(started)).json()["files"][0]
        self.assertEqual(first["stored_name"], second["stored_name"])
        self.assertIsNone(self.storage.object_size(started["objectKey"]))

    async def test_missing_object(self):
        started = (await self.start()).json()  # never uploaded
        res = await self.complete(started)
        self.assertEqual(res.status_code, 404)

    async def test_size_mismatch(self):
        started = (await self.start(size=len(CUBE_ISH) + 50)).json()
        # Write a shorter object straight to the session key.
        self.storage._provider().put(started["objectKey"], CUBE_ISH, "application/octet-stream")
        res = await self.complete(started)
        self.assertEqual(res.status_code, 400)
        self.assertIsNone(self.storage.object_size(started["objectKey"]))

    async def test_not_an_stl(self):
        junk = b"PK\x03\x04" + b"\x00" * 300  # a zip, say
        started = await self.upload(content=junk)
        res = await self.complete(started)
        self.assertEqual(res.status_code, 400)
        self.assertIn("STL", res.json()["detail"])
        self.assertIsNone(self.storage.object_size(started["objectKey"]))
        self.db.uploadedfile.create.assert_not_called()

    async def test_another_users_session(self):
        self.user = {"id": "cust-1", "role": "customer"}
        started = await self.upload()
        self.user = {"id": "cust-2", "role": "customer"}
        self.assertEqual((await self.complete(started)).status_code, 403)
        self.user = None  # a guest can't claim a signed-in user's upload either
        self.assertEqual((await self.complete(started)).status_code, 403)
        self.user = {"id": "cust-1", "role": "customer"}
        self.assertEqual((await self.complete(started)).status_code, 200)

    async def test_token_for_another_key(self):
        a = await self.upload()
        b = (await self.start()).json()
        res = await self.complete(a, objectKey=b["objectKey"])
        self.assertEqual(res.status_code, 403)

    async def test_forged_token(self):
        started = await self.upload()
        body, _sig = started["sessionToken"].split(".")
        res = await self.complete(started, sessionToken=f"{body}.AAAA")
        self.assertEqual(res.status_code, 403)

    async def test_declared_sha_must_match(self):
        res = await self.start(sha256="0" * 64)
        started = res.json()
        await self.put_all(started["uploadUrl"], CUBE_ISH)
        self.assertEqual((await self.complete(started)).status_code, 400)

    async def test_ascii_stl_accepted(self):
        started = await self.upload(content=ASCII_STL)
        f = (await self.complete(started)).json()["files"][0]
        self.assertEqual(f["boundingBoxMm"], stl_bounding_box(ASCII_STL))
        self.assertEqual(f["triangleCount"], 2)

    async def test_large_file_flagged(self):
        claims = SimpleNamespace(size_bytes=FORWARD_MAX_BYTES + 1)
        from app.api.core.upload_limits import too_large_to_forward
        self.assertTrue(too_large_to_forward(claims.size_bytes))
        self.assertFalse(too_large_to_forward(FORWARD_MAX_BYTES))


# ── streaming STL inspection ───────────────────────────────────────────────


class TestStlStreamInspector(unittest.TestCase):

    def _inspect(self, content, chunk):
        ins = StlStreamInspector(len(content))
        for i in range(0, len(content), chunk):
            ins.feed(content[i:i + chunk])
        return ins.finish()

    def test_binary_matches_whole_file_bbox_at_any_chunk_size(self):
        for chunk in (1, 7, 50, 83, 84, 85, 4096, 10**6):
            r = self._inspect(CUBE_ISH, chunk)
            self.assertEqual(r.kind, "binary")
            self.assertEqual(r.triangle_count, 3)
            self.assertEqual(r.bbox, stl_bounding_box(CUBE_ISH), chunk)
            self.assertEqual(r.sha256, hashlib.sha256(CUBE_ISH).hexdigest())

    def test_ascii_matches_whole_file_bbox(self):
        for chunk in (1, 13, 4096):
            r = self._inspect(ASCII_STL, chunk)
            self.assertEqual(r.kind, "ascii")
            self.assertEqual(r.bbox, stl_bounding_box(ASCII_STL))

    def test_binary_with_solid_header_and_exact_size_is_binary(self):
        content = b"solid exported" + CUBE_ISH[14:]
        self.assertEqual(self._inspect(content, 64).kind, "binary")

    def test_non_stl_refused_on_the_first_chunk(self):
        junk = b"<html>" + b"x" * 10_000
        ins = StlStreamInspector(len(junk))
        with self.assertRaises(NotAnStl):
            ins.feed(junk[:4096])

    def test_whitespace_free_payload_refused_with_bounded_memory(self):
        """Security review P1: "solid" + 290 MB with no space or line break
        once grew the carry-over to the whole file (~585 MB peak) and then
        passed as an ASCII STL. Fed 1 MiB at a time, 32 MiB of it must be
        refused early, with memory a small multiple of one chunk."""
        import tracemalloc

        chunk = 1024 * 1024
        total = 32 * chunk
        ins = StlStreamInspector(total + 20)
        tracemalloc.start()
        try:
            with self.assertRaises(NotAnStl):
                ins.feed(b"solid" + b"x" * (chunk - 5))
                for _ in range(31):
                    ins.feed(b"x" * chunk)
                ins.feed(b"\nvertex 1 2 3\n")
                ins.finish()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 6 * chunk, f"peak {peak / chunk:.1f} MiB for 1 MiB chunks")

    def test_ascii_with_no_complete_facet_refused(self):
        for content in (
            b"solid empty\nendsolid empty\n",
            b"solid one\n facet normal 0 0 1\n  outer loop\n   vertex 1 2 3\n",
        ):
            with self.subTest(content=content[:20]):
                with self.assertRaises(NotAnStl):
                    self._inspect(content, 7)

    def test_truncated_binary_refused(self):
        content = CUBE_ISH[:-10]
        with self.assertRaises(NotAnStl):
            self._inspect(content, 64)


class _LazyBinaryStl(io.RawIOBase):
    """A ~300 MB binary STL produced on demand: never exists in memory.
    Records every read size."""

    def __init__(self, triangles: int):
        self.triangles = triangles
        self.size = 84 + 50 * triangles
        self.pos = 0
        self.read_sizes = []
        self.max_returned = 0
        tri = struct.pack("<3f", 0, 0, 1) + struct.pack("<9f", 0, 0, 0, 100, 0, 0, 0, 200, 50) + b"\x00\x00"
        self.block = tri * 20000  # 1 MB of whole triangles

    def _byte_at(self, start, n):
        if start < 84:
            head = b"\x00" * 80 + struct.pack("<I", self.triangles)
            first = head[start:min(84, start + n)]
            return first + self._byte_at(84, n - len(first)) if n > len(first) else first
        out = bytearray()
        off = (start - 84) % len(self.block)
        while len(out) < n:
            piece = self.block[off:off + (n - len(out))]
            out += piece
            off = 0
        return bytes(out)

    def read(self, n=-1):
        self.read_sizes.append(n)
        if n is None or n < 0:
            raise AssertionError("read() of the whole object")
        n = min(n, self.size - self.pos)
        if n <= 0:
            return b""
        data = self._byte_at(self.pos, n)
        self.pos += n
        self.max_returned = max(self.max_returned, len(data))
        return data


class _FakeGcsBlob:
    def __init__(self, bucket, name):
        self.bucket, self.name = bucket, name
        self.custom_time = None

    @property
    def size(self):
        return self.bucket.objects[self.name].size

    def open(self, mode, chunk_size=None):
        self.bucket.opened.append((self.name, mode, chunk_size))
        return self.bucket.objects[self.name]

    def create_resumable_upload_session(self, **kwargs):
        self.bucket.sessions.append((self.name, kwargs, self.custom_time))
        return f"https://storage.googleapis.com/upload/storage/v1/b/x/o?uploadType=resumable&upload_id={self.name}"

    def exists(self):
        return self.name in self.bucket.objects

    def patch(self):
        pass

    def delete(self):
        self.bucket.objects.pop(self.name, None)
        self.bucket.deleted.append(self.name)


class _FakeGcsBucket:
    def __init__(self):
        self.objects, self.opened, self.sessions, self.deleted, self.copies = {}, [], [], [], []

    def blob(self, name):
        return _FakeGcsBlob(self, name)

    def get_blob(self, name):
        return _FakeGcsBlob(self, name) if name in self.objects else None

    def copy_blob(self, blob, dest, new_name=None, if_generation_match=None):
        self.copies.append((blob.name, new_name, if_generation_match))
        self.objects[new_name] = self.objects[blob.name]
        return _FakeGcsBlob(self, new_name)


class TestGcsProviderStreaming(unittest.TestCase):

    def setUp(self):
        self.bucket = _FakeGcsBucket()
        client = MagicMock()
        client.bucket.return_value = self.bucket
        self.storage = StorageService(upload_dir=tempfile.mkdtemp(), backend="gcs", gcs_bucket="b", gcs_client=client)

    def test_large_object_is_hashed_in_8_mib_chunks(self):
        """~300 MB, never read whole: every read is one 8 MiB chunk."""
        triangles = (MAX_DIRECT_UPLOAD_BYTES - 84) // 50
        big = _LazyBinaryStl(triangles)
        key = du.new_session_key()
        self.bucket.objects[key] = big
        result = du.inspect_stored_upload(self.storage, key, big.size)
        self.assertEqual(self.bucket.opened, [(key, "rb", du.READ_CHUNK_BYTES)])
        self.assertEqual(du.READ_CHUNK_BYTES, 8 * 1024 * 1024)
        self.assertTrue(all(n == du.READ_CHUNK_BYTES for n in big.read_sizes), set(big.read_sizes))
        self.assertLessEqual(big.max_returned, du.READ_CHUNK_BYTES)
        self.assertEqual(len(big.read_sizes), -(-big.size // du.READ_CHUNK_BYTES) + 1)
        self.assertEqual(result.size_bytes, big.size)
        self.assertEqual(result.triangle_count, triangles)
        self.assertEqual(result.bbox, [100.0, 200.0, 50.0])
        # The hash is of the real bytes.
        again = _LazyBinaryStl(triangles)
        h = hashlib.sha256()
        while chunk := again.read(du.READ_CHUNK_BYTES):
            h.update(chunk)
        self.assertEqual(result.sha256, h.hexdigest())

    def test_session_is_resumable_sized_and_create_only(self):
        url = self.storage.create_direct_upload_session("quote/direct/" + "a" * 32 + ".stl", 1234,
                                                        "application/octet-stream", "https://app.example")
        self.assertIn("uploadType=resumable", url)
        name, kwargs, custom_time = self.bucket.sessions[0]
        self.assertEqual(kwargs["size"], 1234)
        self.assertEqual(kwargs["origin"], "https://app.example")
        self.assertEqual(kwargs["if_generation_match"], 0)
        self.assertIsNone(kwargs["checksum"])
        self.assertIsNotNone(custom_time)  # under the quote/ lifecycle rule

    def test_adopt_moves_to_content_key(self):
        key = du.new_session_key()
        self.bucket.objects[key] = io.BytesIO(CUBE_ISH)
        sha = hashlib.sha256(CUBE_ISH).hexdigest()
        dst = self.storage.adopt_direct_upload(key, sha, ".stl")
        self.assertEqual(dst, f"quote/{sha}.stl")
        self.assertEqual(self.bucket.copies, [(key, dst, 0)])
        self.assertNotIn(key, self.bucket.objects)

    def test_adopt_dedupe_hit_deletes_session_object_without_copy(self):
        sha = hashlib.sha256(CUBE_ISH).hexdigest()
        self.bucket.objects[f"quote/{sha}.stl"] = io.BytesIO(CUBE_ISH)
        key = du.new_session_key()
        self.bucket.objects[key] = io.BytesIO(CUBE_ISH)
        self.storage.adopt_direct_upload(key, sha, ".stl")
        self.assertEqual(self.bucket.copies, [])
        self.assertIn(key, self.bucket.deleted)


# ── big files go to manual review, never to slicer/DFM as bytes ────────────


def _pricing_deps(uploaded_file):
    from app.services.quote_calculation import PricingDeps

    kwargs = {f: MagicMock(name=f) for f in PricingDeps.__dataclass_fields__}
    db = MagicMock()
    db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
    kwargs["db"] = db
    kwargs["run_in_threadpool"] = AsyncMock(return_value=(None, "missing", 404))
    kwargs["httpx_async_client"] = MagicMock(name="httpx")
    return PricingDeps(**kwargs)


class TestLargeFileManualReview(unittest.IsolatedAsyncioTestCase):

    def _request(self):
        return SimpleNamespace(uploadedFileId=str(uuid.uuid4()), config=MagicMock())

    def _file(self, size):
        return SimpleNamespace(
            id="uf", originalName="big.stl", fileSizeBytes=size,
            fileUrl="http://x/api/files/quote/" + "ab" * 32 + ".stl", fileType=".stl",
        )

    async def test_large_file_is_422_manual_review_without_download_or_slice(self):
        from app.services.quote_calculation import calculate_quote_price

        deps = _pricing_deps(self._file(200_000_000))
        with patch.dict(os.environ, FLAG_ON):
            with self.assertRaises(HTTPException) as ctx:
                await calculate_quote_price(self._request(), None, deps=deps)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.detail["code"], "LARGE_FILE")
        self.assertEqual(
            ctx.exception.detail["message"],
            "This file is large, so our team will price it and get back to you shortly.",
        )
        self.assertTrue(ctx.exception.detail["requiresManualReview"])
        deps.run_in_threadpool.assert_not_called()  # never downloaded
        deps.httpx_async_client.assert_not_called()  # never sent to the slicer

    async def test_just_over_the_forward_limit_with_flag_on(self):
        from app.services.quote_calculation import calculate_quote_price

        deps = _pricing_deps(self._file(FORWARD_MAX_BYTES + 1))
        with patch.dict(os.environ, FLAG_ON):
            with self.assertRaises(HTTPException) as ctx:
                await calculate_quote_price(self._request(), None, deps=deps)
        self.assertEqual(ctx.exception.status_code, 422)

    async def test_flag_off_a_file_at_the_upload_limit_is_downloaded_as_before(self):
        from app.services.quote_calculation import calculate_quote_price

        deps = _pricing_deps(self._file(FORWARD_MAX_BYTES))
        with patch.dict(os.environ, FLAG_OFF):
            with self.assertRaises(HTTPException) as ctx:
                await calculate_quote_price(self._request(), None, deps=deps)
        self.assertEqual(ctx.exception.status_code, 404)  # the mocked download said "missing"
        deps.run_in_threadpool.assert_called_once()
        self.assertIs(deps.run_in_threadpool.call_args.args[0], deps.storage_service.get_file_content)

    async def test_forward_limit_is_31_mib_under_cloud_runs_32_mib(self):
        self.assertEqual(FORWARD_MAX_BYTES, 32_505_856)
        self.assertLess(FORWARD_MAX_BYTES + 1024 * 1024, 32 * 1024 * 1024 + 1)

    async def test_flag_off_a_31_mb_stored_file_is_sliced_as_on_main(self):
        """Re-review P2: files of 30 MB to ~32 MiB were stored before #696
        (Cloud Run was the only cap) and main still slices them."""
        from app.services.quote_calculation import calculate_quote_price

        deps = _pricing_deps(self._file(31_000_000))
        with patch.dict(os.environ, FLAG_OFF):
            with self.assertRaises(HTTPException) as ctx:
                await calculate_quote_price(self._request(), None, deps=deps)
        self.assertEqual(ctx.exception.status_code, 404)  # downloaded (mock: missing), not 422
        self.assertIs(deps.run_in_threadpool.call_args.args[0], deps.storage_service.get_file_content)

    async def test_flag_off_31_5_mib_goes_to_manual_review_with_a_reason(self):
        from app.services.quote_calculation import calculate_quote_price

        deps = _pricing_deps(self._file(int(31.5 * 1024 * 1024)))
        with patch.dict(os.environ, FLAG_OFF):
            with self.assertRaises(HTTPException) as ctx:
                await calculate_quote_price(self._request(), None, deps=deps)
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.detail["code"], "LARGE_FILE")
        self.assertIn("31 MiB", ctx.exception.detail["reason"])
        # The smallest size not priced automatically: one byte over 31 MiB.
        self.assertEqual(ctx.exception.detail["limitBytes"], 32_505_857)
        deps.run_in_threadpool.assert_not_called()

    async def test_small_file_with_flag_on_is_downloaded(self):
        from app.services.quote_calculation import calculate_quote_price

        deps = _pricing_deps(self._file(5_000_000))
        with patch.dict(os.environ, FLAG_ON):
            with self.assertRaises(HTTPException) as ctx:
                await calculate_quote_price(self._request(), None, deps=deps)
        self.assertEqual(ctx.exception.status_code, 404)
        deps.run_in_threadpool.assert_called_once()

    async def test_rotate_refuses_a_large_file_before_download(self):
        big = self._file(200_000_000)
        with patch.dict(os.environ, FLAG_ON), \
             patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=_no_rate_limit), \
             patch("app.api.routes.rotate.db") as db, \
             patch("app.api.routes.rotate.storage_service") as storage:
            db.uploadedfile.find_first = AsyncMock(return_value=big)
            async with AsyncClient(transport=ASGITransport(app=app), base_url=BASE) as client:
                res = await client.post("/api/files/rotate-and-save", json={
                    "fileUrl": big.fileUrl, "rotationXDeg": 90, "rotationYDeg": 0, "rotationZDeg": 0,
                })
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["detail"]["code"], "LARGE_FILE")
        storage.get_file_content.assert_not_called()


class TestGetFileStreamsLargeObjects(_RouteBase):

    async def test_large_object_streamed_in_chunks(self):
        await self._streams(FLAG_ON)

    async def test_large_object_streamed_with_the_flag_off(self):
        """Security review P2: after a rollback (flag off) a stored 300 MB
        file must still stream, not load whole."""
        await self._streams(FLAG_OFF)

    async def _streams(self, env):
        sha = "cd" * 32
        key = f"quote/{sha}.stl"
        content = os.urandom(1000)
        self.storage._provider().put(key, content, "application/octet-stream")
        reads = []
        real_iter = self.storage.iter_chunks

        def counting_iter(k, n):
            for c in real_iter(k, n):
                reads.append(len(c))
                yield c

        with patch.dict(os.environ, env), \
             patch.object(self.storage, "iter_chunks", side_effect=counting_iter), \
             patch("app.api.routes.upload.file_links.REQUIRE_SIGNATURE", False), \
             patch("app.api.routes.upload.storage_service", self.storage), \
             patch("app.api.routes.upload.FORWARD_MAX_BYTES", 100), \
             patch("app.api.routes.upload.STREAM_CHUNK_BYTES", 64), \
             patch.object(self.storage, "get_file_content", side_effect=AssertionError("loaded whole")):
            res = await self.client.get(f"/api/files/{key}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.content, content)
        self.assertEqual(res.headers["content-length"], "1000")
        self.assertEqual(reads, [64] * 15 + [40])


if __name__ == "__main__":
    unittest.main()
