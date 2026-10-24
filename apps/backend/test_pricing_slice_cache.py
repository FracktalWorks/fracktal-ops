"""Pricing reuses a slice of the same file with the same settings (2026-10-24).

/pricing/calculate used to send the part to CuraEngine on every Calculate, so
re-pricing a large part meant the full 10 s - 3 min slice again. A reused
slice is the same real slice: the price must not change, and any change to a
setting the slicer sees must slice again.
"""
import io
import os
import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

import trimesh  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from prisma.enums import ProcessFamily  # noqa: E402

from main import app  # noqa: E402
from app.services import machine_selection, reference_cache  # noqa: E402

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


class PricingReusesSlices(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.table = FakeSliceCacheTable()
        self.slicer_calls = 0
        self.slicer_status = 200

    async def _calculate(self, infill=20.0):
        uploaded_file = MagicMock(id=str(uuid.uuid4()), fileUrl="http://t/api/files/quote/x.stl", originalName="part.stl",
                                  boundingBoxX=10.0, boundingBoxY=10.0, boundingBoxZ=10.0, geometryHash="h")
        process = MagicMock(id="proc-fdm", family=ProcessFamily.fdm, multiplier=1.0)
        pla = MagicMock(id="mat-pla", family=ProcessFamily.fdm, pricePerGram=8.0, density=1.24, slicerMaterialKey="pla",
                        marginPercent=None, pricePerArea=None, startupCostBase=None, machineCostPerHour=None,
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
                resp = MagicMock(status_code=test.slicer_status)
                resp.json.return_value = SLICE if test.slicer_status == 200 else {"detail": "slicer exploded"}
                return resp

        config = {"settings": {"DFM_MIN_SCORE": 30.0}, "dfmRules": {}, "processParams": {}, "charges": []}
        with patch("app.api.routes.pricing.db") as db, \
             patch("app.services.reference_cache.db") as ref_db, \
             patch("app.services.slice_cache.db", MagicMock(slicecache=self.table)), \
             patch("app.api.routes.pricing.storage_service.get_file_content", return_value=(_stl(), None, 200)), \
             patch("app.api.routes.pricing.httpx.AsyncClient", return_value=FakeSlicer()), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=AsyncMock(return_value={"printability_score": 0.9})), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=config)):
            db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
            db.uploadedfile.update = AsyncMock()
            db.quotelineitem.create = AsyncMock(return_value=MagicMock(id=str(uuid.uuid4())))
            db.machine.find_many = AsyncMock(return_value=[machine])  # the old, uncached path
            db.machinematerial.find_many = AsyncMock(return_value=[])
            ref_db.process.find_many = AsyncMock(return_value=[process])
            ref_db.material.find_many = AsyncMock(return_value=[pla])
            ref_db.machine.find_many = AsyncMock(return_value=[machine])
            ref_db.machinematerial.find_many = AsyncMock(return_value=[])
            ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            ref_db.parameterset.find_many = AsyncMock(return_value=[])
            reference_cache.invalidate()
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
                res = await client.post("/api/pricing/calculate", json={
                    "uploadedFileId": uploaded_file.id,
                    "config": {"processId": "proc-fdm", "materialId": "mat-pla", "quantity": 1, "infillPercent": infill},
                })
        reference_cache.invalidate()
        return res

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
