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
    file = MagicMock()
    file.read = AsyncMock(return_value=content)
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

        with patch("app.api.routes.slicer.db") as mock_db, \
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

        with patch("app.api.routes.slicer.db") as mock_db, \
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

        with patch("app.api.routes.slicer.db") as mock_db:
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


if __name__ == "__main__":
    unittest.main()
