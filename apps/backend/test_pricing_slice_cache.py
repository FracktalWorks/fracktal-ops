"""Pricing reuses a slice of the same file with the same settings (2026-10-24).

/pricing/calculate used to send the part to CuraEngine on every Calculate, so
re-pricing a large part meant the full 10 s - 3 min slice again. A reused
slice is the same real slice: the price must not change, and any change to a
setting the slicer sees must slice again.
"""
import asyncio
import contextlib
import io
import os
import time
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

import trimesh  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from prisma.enums import ProcessFamily  # noqa: E402

from main import app  # noqa: E402
from app.services import machine_selection, reference_cache, slice_cache  # noqa: E402
from app.services.circuit_breaker import CircuitBreaker  # noqa: E402

SLICE = {
    "geometry": {"volumeMm3": 1000.0, "surfaceAreaMm2": 600.0, "boundingBox": [10.0, 10.0, 10.0],
                 "triangleCount": 12, "isManifold": True},
    "slicer": {"printTimeSeconds": 1800.0, "filamentGrams": 12.4, "filamentMeters": 4.1,
               "filamentVolumeMm3": 10000.0, "massGrams": 12.4, "layers": 50, "supportVolumeMm3": 0.0,
               "infillVolumeMm3": 2000.0, "shellVolumeMm3": 8000.0, "wallTimeS": 900.0,
               "infillTimeS": 600.0, "supportTimeS": 0.0, "skirtTimeS": 10.0},
}


def _stl() -> bytes:
    buf = io.BytesIO()
    trimesh.creation.box(extents=[10, 10, 10]).export(buf, file_type="stl")
    return buf.getvalue()


class FakeSliceCacheTable:
    """slice_cache's table, in memory."""

    def __init__(self, broken=False):
        self.rows: dict = {}
        self.broken = broken

    async def find_unique(self, where):
        if self.broken:
            raise RuntimeError("database unavailable")
        return self.rows.get(where["cacheKey"])

    async def update(self, where, data):
        return None

    async def create(self, data):
        if data["cacheKey"] in self.rows:
            raise RuntimeError("unique constraint")
        bbox = {"boundingBoxX": data["boundingBoxX"], "boundingBoxY": data["boundingBoxY"], "boundingBoxZ": data["boundingBoxZ"]}
        self.rows[data["cacheKey"]] = MagicMock(id=str(uuid.uuid4()), **{k: v for k, v in data.items() if k not in bbox}, **bbox)

    async def delete_many(self, where):
        return 0


class PricingApp(unittest.IsolatedAsyncioTestCase):
    """/pricing/calculate against a fake slicer and cached reference rows.
    Subclasses may set `material_rate` (PLA's own ₹/hr) and `pair_rates`
    (MachineMaterial rows) before calling _app()."""
    material_rate = None
    pair_rates: list = []

    async def asyncSetUp(self):
        # Every test starts with a fresh per-IP compute budget, whatever ran
        # before it in the same process (the limiter has its own tests).
        from app.api.core import rate_limit
        rate_limit._request_counts.clear()
        self.table = FakeSliceCacheTable()
        self.slicer_calls = 0
        self.slicer_status = 200
        self.breaker = CircuitBreaker(name="test-slicer", failure_threshold=3, cooldown_seconds=30.0)
        # Requests that reached single_flight; the fake slicer holds the
        # first slice until `hold_until` requests have joined it.
        self.joined = 0
        self.hold_until = 0

    @contextlib.asynccontextmanager
    async def _app(self):
        process = MagicMock(id="proc-fdm", family=ProcessFamily.fdm, multiplier=1.0)
        pla = MagicMock(id="mat-pla", family=ProcessFamily.fdm, pricePerGram=8.0, density=1.24, slicerMaterialKey="pla",
                        marginPercent=None, pricePerArea=None, startupCostBase=None, machineCostPerHour=self.material_rate,
                        printTemperatureC=210.0)
        pla.name = "PLA"
        machine = MagicMock(id="m-julia", isAvailable=True, family=ProcessFamily.fdm, costPerHour=100.0,
                            slicerPrinterId="julia_250", buildVolumeX=250, buildVolumeY=250, buildVolumeZ=300,
                            maxNozzleTempC=300.0)
        machine.name = "Julia 250"
        test = self

        class FakeSlicer:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def post(self, url, *a, **kw):
                test.slicer_calls += 1
                deadline = time.monotonic() + 5
                while test.joined < test.hold_until and time.monotonic() < deadline:
                    await asyncio.sleep(0.01)
                resp = MagicMock(status_code=test.slicer_status)
                resp.json.return_value = SLICE if test.slicer_status == 200 else {"detail": "slicer exploded"}
                return resp

        real_single_flight = slice_cache.single_flight

        async def counting_single_flight(key, make):
            test.joined += 1
            return await real_single_flight(key, make)

        config = {"settings": {"DFM_MIN_SCORE": 30.0}, "dfmRules": {}, "processParams": {}, "charges": []}
        with patch("app.api.routes.pricing.db") as db, \
             patch("app.services.reference_cache.db") as ref_db, \
             patch("app.services.slice_cache.db", MagicMock(slicecache=self.table)), \
             patch("app.services.slice_cache.single_flight", counting_single_flight), \
             patch("app.api.routes.pricing.SLICER_SERVICE_BREAKER", self.breaker), \
             patch("app.api.routes.pricing.get_cloud_run_identity_token", return_value=None), \
             patch("app.api.routes.pricing.storage_service.get_file_content", return_value=(_stl(), None, 200)), \
             patch("app.api.routes.pricing.httpx.AsyncClient", side_effect=lambda *a, **kw: FakeSlicer()), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=AsyncMock(return_value={"printability_score": 0.9})), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=config)):
            db.uploadedfile.find_unique = AsyncMock(side_effect=lambda **kw: MagicMock(
                id=kw["where"]["id"], fileUrl="http://t/api/files/quote/x.stl", originalName="part.stl",
                boundingBoxX=10.0, boundingBoxY=10.0, boundingBoxZ=10.0, geometryHash="h"))
            db.uploadedfile.update = AsyncMock()
            db.quotelineitem.create = AsyncMock(side_effect=lambda **kw: MagicMock(id=str(uuid.uuid4())))
            ref_db.process.find_many = AsyncMock(return_value=[process])
            ref_db.material.find_many = AsyncMock(return_value=[pla])
            ref_db.machine.find_many = AsyncMock(return_value=[machine])
            ref_db.machinematerial.find_many = AsyncMock(return_value=list(self.pair_rates))
            ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            ref_db.parameterset.find_many = AsyncMock(return_value=[])
            reference_cache.invalidate()
            try:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
                    yield client
            finally:
                reference_cache.invalidate()

    @staticmethod
    async def _post(client, infill=20.0):
        return await client.post("/api/pricing/calculate", json={
            "uploadedFileId": str(uuid.uuid4()),
            "config": {"processId": "proc-fdm", "materialId": "mat-pla", "quantity": 1, "infillPercent": infill},
        })

    async def _calculate(self, infill=20.0):
        async with self._app() as client:
            return await self._post(client, infill)


class PricingReusesSlices(PricingApp):

    async def test_the_same_part_and_settings_reuse_the_slice_and_the_price(self):
        first = await self._calculate()
        second = await self._calculate()
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(self.slicer_calls, 1)
        self.assertEqual(second.json()["total_price"], first.json()["total_price"])
        self.assertEqual(second.json()["slicer"]["printTimeSeconds"], 1800.0)

    async def test_a_different_setting_slices_again(self):
        await self._calculate(infill=20.0)
        await self._calculate(infill=40.0)
        self.assertEqual(self.slicer_calls, 2)

    async def test_a_failed_slice_is_not_cached(self):
        self.slicer_status = 500
        await self._calculate()
        self.assertEqual(self.table.rows, {})

    async def test_an_unreadable_cache_still_prices(self):
        self.table.broken = True
        res = await self._calculate()
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.slicer_calls, 1)

    async def test_identical_requests_at_the_same_time_share_one_slice(self):
        self.hold_until = 3
        async with self._app() as client:
            responses = await asyncio.gather(*(self._post(client) for _ in range(3)))
        self.assertEqual([r.status_code for r in responses], [200, 200, 200], [r.text for r in responses])
        self.assertEqual(self.slicer_calls, 1)
        self.assertEqual(len({r.json()["total_price"] for r in responses}), 1)
        self.assertEqual(len(self.table.rows), 1)

    async def test_different_settings_at_the_same_time_slice_separately(self):
        self.hold_until = 2
        async with self._app() as client:
            responses = await asyncio.gather(self._post(client, 20.0), self._post(client, 40.0))
        self.assertEqual([r.status_code for r in responses], [200, 200])
        self.assertEqual(self.slicer_calls, 2)

    async def test_a_shared_failure_reaches_everyone_and_counts_once(self):
        self.slicer_status = 500
        self.hold_until = 3
        async with self._app() as client:
            responses = await asyncio.gather(*(self._post(client) for _ in range(3)))
        self.assertEqual([r.status_code for r in responses], [500, 500, 500])
        self.assertEqual(self.slicer_calls, 1)
        # Three separate slices failing would have opened the breaker.
        self.assertFalse(self.breaker.is_open)

    async def test_a_stored_slice_is_served_while_the_slicer_is_down(self):
        first = await self._calculate()
        for _ in range(3):
            self.breaker.record_failure()
        self.assertTrue(self.breaker.is_open)
        again = await self._calculate()
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()["total_price"], first.json()["total_price"])
        uncached = await self._calculate(infill=40.0)
        self.assertEqual(uncached.status_code, 503)
        self.assertEqual(self.slicer_calls, 1)


class SingleFlight(unittest.IsolatedAsyncioTestCase):
    async def test_a_caller_leaving_does_not_cancel_the_slice(self):
        release = asyncio.Event()
        runs = []

        async def slice_once():
            runs.append(1)
            await release.wait()
            return {"slice": "done"}

        leaver = asyncio.ensure_future(slice_cache.single_flight("k", slice_once))
        stayer = asyncio.ensure_future(slice_cache.single_flight("k", slice_once))
        await asyncio.sleep(0)
        leaver.cancel()
        release.set()
        self.assertEqual(await stayer, {"slice": "done"})
        self.assertEqual(runs, [1])
        with self.assertRaises(asyncio.CancelledError):
            await leaver

    async def test_the_slice_finishes_when_every_caller_left(self):
        release = asyncio.Event()
        finished = asyncio.Event()

        async def slice_once():
            await release.wait()
            finished.set()
            return {}

        only = asyncio.ensure_future(slice_cache.single_flight("k2", slice_once))
        await asyncio.sleep(0)
        only.cancel()
        release.set()
        await asyncio.wait_for(finished.wait(), 1)  # so its result is still stored
        await asyncio.sleep(0)
        self.assertNotIn("k2", slice_cache._in_flight)

    async def test_a_later_request_starts_a_new_run(self):
        runs = []

        async def slice_once():
            runs.append(1)
            return {}

        await slice_cache.single_flight("k3", slice_once)
        await slice_cache.single_flight("k3", slice_once)
        self.assertEqual(len(runs), 2)  # the second one reads the stored slice instead


class Pruning(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        slice_cache._last_prune = None

    def tearDown(self):
        slice_cache._last_prune = None

    async def test_deletes_rows_unused_for_the_keep_period_once_a_day(self):
        table = MagicMock(delete_many=AsyncMock(return_value=4))
        with patch("app.services.slice_cache.db", MagicMock(slicecache=table)):
            await slice_cache.prune_if_due()
            await slice_cache.prune_if_due()
        table.delete_many.assert_awaited_once()
        cutoff = table.delete_many.await_args.kwargs["where"]["lastAccessedAt"]["lt"]
        expected = datetime.now(timezone.utc) - timedelta(days=slice_cache.SLICE_CACHE_KEEP_DAYS)
        self.assertLess(abs((cutoff - expected).total_seconds()), 5)

    async def test_runs_again_after_a_day(self):
        table = MagicMock(delete_many=AsyncMock(return_value=0))
        with patch("app.services.slice_cache.db", MagicMock(slicecache=table)):
            await slice_cache.prune_if_due()
            slice_cache._last_prune -= slice_cache.PRUNE_EVERY_S + 1
            await slice_cache.prune_if_due()
        self.assertEqual(table.delete_many.await_count, 2)

    async def test_a_failed_cleanup_never_fails_a_slice_and_is_not_retried_at_once(self):
        table = MagicMock(delete_many=AsyncMock(side_effect=RuntimeError("database unavailable")),
                          create=AsyncMock())
        with patch("app.services.slice_cache.db", MagicMock(slicecache=table)):
            await slice_cache.store("key", "hash", {}, SLICE)
            await slice_cache.store("key2", "hash", {}, SLICE)
        self.assertEqual(table.create.await_count, 2)
        table.delete_many.assert_awaited_once()


class MachineSelectionFromCachedRows(unittest.IsolatedAsyncioTestCase):
    def _machine(self, id, cost, family=ProcessFamily.fdm, available=True):
        m = MagicMock(id=id, isAvailable=available, family=family, costPerHour=cost, slicerPrinterId=id,
                      buildVolumeX=250, buildVolumeY=250, buildVolumeZ=300, maxNozzleTempC=300.0)
        m.name = id
        return m

    async def test_cached_rows_pick_the_same_machine_without_queries(self):
        rows = [self._machine("cheap", 100.0), self._machine("dear", 220.0),
                self._machine("sla", 10.0, family=ProcessFamily.sla), self._machine("off", 5.0, available=False)]
        override = MagicMock(machineId="dear", materialId="mat-pla", isActive=True, costPerHourOverride=50.0)
        db = MagicMock()
        db.machine.find_many = AsyncMock(return_value=[r for r in rows if r.isAvailable and r.family == "fdm"])
        db.machinematerial.find_many = AsyncMock(return_value=[override])

        from_db = await machine_selection.select_machine(db, [10, 10, 10], "fdm", 210.0, material_id="mat-pla")
        from_cache_db = MagicMock()
        from_cache = await machine_selection.select_machine(
            from_cache_db, [10, 10, 10], "fdm", 210.0, material_id="mat-pla",
            machines=rows, machine_materials=[override])

        self.assertEqual(from_cache, from_db)
        self.assertEqual(from_cache["id"], "dear")  # the material override makes it the cheapest
        from_cache_db.machine.find_many.assert_not_called()
        from_cache_db.machinematerial.find_many.assert_not_called()


if __name__ == "__main__":
    unittest.main()
