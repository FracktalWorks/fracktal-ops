"""
Slice-cache proxy — unit tests
================================
Tests for app/api/routes/slicer.py::analyze_slicer. Pins the exact bug
found and fixed 2026-08-06: the cache WRITE read slicer_result[key]
directly instead of slicer_result["slicer"][key]/["geometry"][key] (the
real AnalyzeResponse shape from apps/slicer-service/models.py is
NESTED, not flat) — every cached row silently stored zeros regardless
of the real slice result. The cache READ (a hit) then returned a flat,
differently-shaped response with no "geometry" key at all, which every
downstream consumer (analysis.geometry, analysis.slicer) could never
have parsed correctly.

Mocks db and httpx — no real DB, no real slicer-service, no real
FastAPI TestClient (this repo has no route-test infra yet, see
CLAUDE.md). Calls the route function directly with mock Request/
UploadFile objects, matching the shape of what FastAPI would supply.
"""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api.routes.slicer import analyze_slicer


def make_mock_request(config_params: dict):
    """A mock Request whose .form() returns config fields + a 'file' entry
    that analyze_slicer's own loop skips (it filters out key == 'file')."""
    form_data = MagicMock()
    items = list(config_params.items()) + [("file", "ignored-by-loop")]
    form_data.items = MagicMock(return_value=items)
    request = MagicMock()
    request.form = AsyncMock(return_value=form_data)
    return request


def make_mock_file(content: bytes = b"fake-stl-bytes"):
    # Behaves like a real UploadFile stream: read(n) returns up to n bytes and
    # then b"" at EOF. (A mock that returns the whole content on every call
    # never signals EOF, so a chunked reader loops until its size cap.)
    import io
    stream = io.BytesIO(content)
    file = MagicMock()
    file.read = AsyncMock(side_effect=lambda size=-1: stream.read(size))
    file.filename = "test.stl"
    file.content_type = "model/stl"
    return file


REAL_ANALYZE_RESPONSE = {
    "geometry": {
        "volumeMm3": 8000.0,
        "surfaceAreaMm2": 2400.0,
        "boundingBox": [20.0, 20.0, 20.0],
        "triangleCount": 12,
        "isManifold": True,
    },
    "slicer": {
        "printTimeSeconds": 3131.0,
        "filamentGrams": 3.45,
        "filamentMeters": 1.16,
        "filamentVolumeMm3": 2788.0,
        "massGrams": 3.45,
        "layers": 49,
        "supportVolumeMm3": 0.0,
        "infillVolumeMm3": 938.6,
        "shellVolumeMm3": 1857.1,
        "wallTimeS": 1566.0,
        "infillTimeS": 1172.5,
        "supportTimeS": 0.0,
        "skirtTimeS": 70.6,
    },
}


class TestCacheMissWritesRealValues(unittest.IsolatedAsyncioTestCase):
    """The regression this bug shape is named for: a cache MISS must
    persist the REAL slicer_result values, not zeros, to the cache row."""

    async def test_cache_write_reads_nested_geometry_and_slicer_correctly(self):
        request = make_mock_request({"infillPercent": "44"})
        file = make_mock_file()

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json = MagicMock(return_value=dict(REAL_ANALYZE_RESPONSE))

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client_cm = AsyncMock()
        mock_client_cm.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cm.__aexit__ = AsyncMock(return_value=False)

        with patch("app.services.slice_cache.db") as mock_db, \
             patch("app.api.routes.slicer.httpx.AsyncClient", return_value=mock_client_cm):
            mock_db.slicecache.find_unique = AsyncMock(return_value=None)  # cache miss
            mock_db.slicecache.create = AsyncMock()

            result: dict = await analyze_slicer(request=request, file=file)

            # The route's own response to the caller must stay correct
            # (this part was never broken — the bug was cache-write-only).
            self.assertEqual(result["geometry"]["volumeMm3"], 8000.0)
            self.assertEqual(result["slicer"]["printTimeSeconds"], 3131.0)
            self.assertFalse(result["cached"])

            # The actual regression: what got persisted to the cache.
            mock_db.slicecache.create.assert_awaited_once()
            written = mock_db.slicecache.create.call_args.kwargs["data"]
            self.assertEqual(written["printTimeSeconds"], 3131.0, "must be the real value, not the 0.0 default")
            self.assertEqual(written["volumeMm3"], 8000.0)
            self.assertEqual(written["filamentGrams"], 3.45)
            self.assertEqual(written["boundingBoxX"], 20.0)
            self.assertEqual(written["isManifold"], True)

    async def test_malformed_slicer_response_is_neither_cached_nor_returned_as_success(self):
        """A 200 with neither 'geometry' nor 'slicer' keys (the shape that
        produced the poisoned zero-value rows found live 2026-08-06) must
        do two things, not just one: skip the cache write (so it doesn't
        replay forever), AND raise instead of handing the malformed body
        back as if it were a real success. An earlier version of this fix
        only did the first half — returning the malformed body let it
        reach InlinePartCard.tsx, which reads slicerResult.slicer.X with
        no further guard, and crashed the whole component (TypeError:
        Cannot read properties of undefined, reading 'filamentGrams'),
        found live the same day."""
        request = make_mock_request({"infillPercent": "20"})
        file = make_mock_file()

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json = MagicMock(return_value={})  # malformed/empty

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client_cm = AsyncMock()
        mock_client_cm.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cm.__aexit__ = AsyncMock(return_value=False)

        with patch("app.services.slice_cache.db") as mock_db, \
             patch("app.api.routes.slicer.httpx.AsyncClient", return_value=mock_client_cm):
            mock_db.slicecache.find_unique = AsyncMock(return_value=None)
            mock_db.slicecache.create = AsyncMock()

            with self.assertRaises(HTTPException) as ctx:
                await analyze_slicer(request=request, file=file)

            self.assertEqual(ctx.exception.status_code, 502)
            mock_db.slicecache.create.assert_not_awaited()


class TestCacheHitReturnsRealShape(unittest.IsolatedAsyncioTestCase):
    """The other half of the same bug: a cache HIT must return the SAME
    {geometry, slicer, cached} shape a miss returns, not a flat dict with
    no geometry key at all."""

    async def test_cache_hit_nests_geometry_and_slicer(self):
        request = make_mock_request({"infillPercent": "44"})
        file = make_mock_file()

        cached_row = MagicMock()
        cached_row.volumeMm3 = 8000.0
        cached_row.surfaceAreaMm2 = 2400.0
        cached_row.boundingBoxX = 20.0
        cached_row.boundingBoxY = 20.0
        cached_row.boundingBoxZ = 20.0
        cached_row.triangleCount = 12
        cached_row.isManifold = True
        cached_row.printTimeSeconds = 3131.0
        cached_row.filamentGrams = 3.45
        cached_row.filamentMeters = 1.16
        cached_row.filamentVolumeMm3 = 2788.0
        cached_row.layers = 49
        cached_row.supportVolumeMm3 = 0.0
        cached_row.infillVolumeMm3 = 938.6
        cached_row.shellVolumeMm3 = 1857.1
        cached_row.wallTimeS = 1566.0
        cached_row.infillTimeS = 1172.5
        cached_row.supportTimeS = 0.0
        cached_row.skirtTimeS = 70.6

        with patch("app.services.slice_cache.db") as mock_db:
            mock_db.slicecache.find_unique = AsyncMock(return_value=cached_row)
            mock_db.slicecache.update = AsyncMock()

            result: dict = await analyze_slicer(request=request, file=file)

            self.assertTrue(result["cached"])
            self.assertIn("geometry", result, "a cache hit with no geometry key breaks every downstream caller")
            self.assertIn("slicer", result, "a cache hit with no slicer key breaks every downstream caller")
            self.assertEqual(result["geometry"]["volumeMm3"], 8000.0)
            self.assertEqual(result["geometry"]["boundingBox"], [20.0, 20.0, 20.0])
            self.assertEqual(result["slicer"]["printTimeSeconds"], 3131.0)
            self.assertEqual(result["slicer"]["filamentGrams"], 3.45)
            mock_db.slicecache.update.assert_awaited_once_with(
                where={"id": cached_row.id},
                data={"hitCount": {"increment": 1}}
            )


class TestCacheKeyCarriesTheSlicerVersion(unittest.IsolatedAsyncioTestCase):
    """Issue #246 gate 2. The key used to be sha256(file hash | config), so
    a slicer-service change that altered what a slice returns left every
    previously cached preview serving the OLD numbers, while a fresh upload
    of the same part got the new ones."""

    FILE_HASH = "a" * 64
    CONFIG = '{"infillPercent": "20"}'

    def test_key_is_deterministic(self):
        from app.api.routes.slicer import build_slice_cache_key
        self.assertEqual(
            build_slice_cache_key(self.FILE_HASH, self.CONFIG),
            build_slice_cache_key(self.FILE_HASH, self.CONFIG),
        )

    def test_bumping_the_version_changes_the_key(self):
        import app.services.slice_cache as route  # the version lives with the key builder
        with patch.object(route, "SLICER_CACHE_VERSION", "v-old"):
            old = route.build_slice_cache_key(self.FILE_HASH, self.CONFIG)
        with patch.object(route, "SLICER_CACHE_VERSION", "v-new"):
            new = route.build_slice_cache_key(self.FILE_HASH, self.CONFIG)
        self.assertNotEqual(old, new, "a version bump must orphan every row written under the old one")

    def test_a_row_written_under_the_pre_versioning_key_can_never_be_hit(self):
        """Every row already in production was written under
        sha256(file|config). The new key must not collide with it, or the
        stale numbers this fix exists to retire would still be served."""
        import hashlib
        import app.api.routes.slicer as route
        legacy = hashlib.sha256((self.FILE_HASH + "|" + self.CONFIG).encode("utf-8")).hexdigest()
        self.assertNotEqual(route.build_slice_cache_key(self.FILE_HASH, self.CONFIG), legacy)

    def test_file_and_config_still_discriminate(self):
        from app.api.routes.slicer import build_slice_cache_key
        base = build_slice_cache_key(self.FILE_HASH, self.CONFIG)
        self.assertNotEqual(base, build_slice_cache_key("b" * 64, self.CONFIG))
        self.assertNotEqual(base, build_slice_cache_key(self.FILE_HASH, '{"infillPercent": "40"}'))

    async def test_the_route_looks_up_the_versioned_key(self):
        """Not just the helper: analyze_slicer itself must query with it."""
        import hashlib
        import app.api.routes.slicer as route
        content = b"fake-stl-bytes"
        request = make_mock_request({"infillPercent": "20"})
        file = make_mock_file(content)

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json = MagicMock(return_value=dict(REAL_ANALYZE_RESPONSE))
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client_cm = AsyncMock()
        mock_client_cm.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cm.__aexit__ = AsyncMock(return_value=False)

        with patch("app.services.slice_cache.db") as mock_db, \
             patch("app.api.routes.slicer.httpx.AsyncClient", return_value=mock_client_cm):
            mock_db.slicecache.find_unique = AsyncMock(return_value=None)
            mock_db.slicecache.create = AsyncMock()
            await analyze_slicer(request=request, file=file)

            expected = route.build_slice_cache_key(
                hashlib.sha256(content).hexdigest(), '{"infillPercent": "20"}'
            )
            looked_up = mock_db.slicecache.find_unique.call_args.kwargs["where"]["cacheKey"]
            written = mock_db.slicecache.create.call_args.kwargs["data"]["cacheKey"]
            self.assertEqual(looked_up, expected)
            self.assertEqual(written, expected)


class TestSlicerErrorsDoNotLeakInternals(unittest.IsolatedAsyncioTestCase):
    """slicer-service answers an unexpected failure with its own exception
    text (detail=str(e)): addresses, paths, library messages. The route logs
    it and sends the caller a fixed message."""

    async def _call(self, status_code: int, detail: str, breaker=None):
        mock_resp = MagicMock()
        mock_resp.status_code = status_code
        mock_resp.text = detail
        mock_resp.json = MagicMock(return_value={"detail": detail})
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client_cm = AsyncMock()
        mock_client_cm.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cm.__aexit__ = AsyncMock(return_value=False)
        with patch("app.services.slice_cache.db") as mock_db, \
             patch("app.api.routes.slicer.SLICER_SERVICE_BREAKER", breaker or MagicMock()), \
             patch("app.api.routes.slicer.httpx.AsyncClient", return_value=mock_client_cm):
            mock_db.slicecache.find_unique = AsyncMock(return_value=None)
            with self.assertRaises(HTTPException) as ctx:
                await analyze_slicer(request=make_mock_request({}), file=make_mock_file())
        return ctx.exception

    async def test_a_5xx_detail_is_not_relayed(self):
        err = await self._call(500, "ConnectError: http://internal-host:8006 refused")
        self.assertEqual(err.status_code, 500)
        self.assertNotIn("internal-host", str(err.detail))
        self.assertEqual(err.detail, "Could not slice this part. Please try again.")

    async def test_a_4xx_detail_naming_a_server_path_is_not_relayed(self):
        err = await self._call(
            400, "Variants directory for model 'x' not found at: /app/profiles/julia/Variants/x"
        )
        self.assertEqual(err.status_code, 400)
        self.assertNotIn("/app/", str(err.detail))

    async def test_a_plain_4xx_message_still_reaches_the_customer(self):
        msg = "The STL file has no valid geometry (empty or corrupted mesh) — re-export the STL and try again."
        err = await self._call(400, msg)
        self.assertEqual((err.status_code, err.detail), (400, msg))

    async def test_an_open_circuit_sends_a_fixed_message(self):
        from app.services.circuit_breaker import CircuitOpenError
        breaker = MagicMock()
        breaker.before_call.side_effect = CircuitOpenError(
            "slicer-service at http://internal-host:8002 is temporarily unavailable (3 consecutive failures)"
        )
        err = await self._call(200, "", breaker=breaker)
        self.assertEqual(err.status_code, 503)
        self.assertNotIn("internal-host", str(err.detail))
        self.assertNotIn("consecutive", str(err.detail))


if __name__ == "__main__":
    unittest.main()
