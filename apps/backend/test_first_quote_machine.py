"""A file's first Calculate picks the machine the same way every later one does.

Found 2026-10-23 on staging: the same ULTEM part priced ₹310.27 on its first
Calculate and ₹368.66 on every later one. Upload stores no geometry and the
slice writes the bounding box back only afterwards, so the first Calculate
had no size: it skipped machine selection and priced on the flat default
rate and the default printer (julia_250, which can't print ULTEM). It now
reads the size from the file itself.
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
from app.services import reference_cache  # noqa: E402
from app.services.stl_bbox import stl_bounding_box  # noqa: E402

VOLTERRA = {"id": "m-volterra", "name": "Volterra 300 ALF", "costPerHour": 220.0,
            "slicerPrinterId": "volterra_300_alf", "buildVolumeMm": [300, 300, 400]}


def _stl(extents, ascii_=False) -> bytes:
    mesh = trimesh.creation.box(extents=extents)
    if ascii_:
        return trimesh.exchange.stl.export_stl_ascii(mesh).encode()
    buf = io.BytesIO()
    mesh.export(buf, file_type="stl")
    return buf.getvalue()


class StlBoundingBox(unittest.TestCase):
    def test_reads_binary_and_ascii_like_the_slicer(self):
        for ascii_ in (False, True):
            self.assertEqual(stl_bounding_box(_stl([23.7, 17.3, 11.1], ascii_)), [23.7, 17.3, 11.1])

    def test_unreadable_input_has_no_size(self):
        self.assertIsNone(stl_bounding_box(b"fake-stl-bytes"))
        self.assertIsNone(stl_bounding_box(b""))


class FirstCalculatePicksTheMachine(unittest.IsolatedAsyncioTestCase):
    async def _calculate(self, *, stored_bbox, content):
        uploaded_file = MagicMock(
            id=str(uuid.uuid4()), fileUrl="http://example.com/api/files/quote/x.stl", originalName="part.stl",
            boundingBoxX=stored_bbox[0] if stored_bbox else None,
            boundingBoxY=stored_bbox[1] if stored_bbox else None,
            boundingBoxZ=stored_bbox[2] if stored_bbox else None,
            geometryHash="h",
        )
        process = MagicMock(id="proc-fdm", family=ProcessFamily.fdm, multiplier=1.0)
        ultem = MagicMock(id="mat-ultem", family=ProcessFamily.fdm, pricePerGram=20.0, density=1.27,
                          slicerMaterialKey="ultem", marginPercent=None, pricePerArea=None, startupCostBase=None,
                          machineCostPerHour=None, printTemperatureC=380.0)
        ultem.name = "ULTEM"
        sent = {}

        class FakeSlicer:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def post(self, url, *a, **kw):
                sent.update(kw.get("data") or {})
                resp = MagicMock(status_code=200)
                resp.json.return_value = {"geometry": {"volumeMm3": 1000.0}, "slicer": {"printTimeSeconds": 600, "filamentGrams": 10.0}}
                return resp

        config = {"settings": {"DFM_MIN_SCORE": 30.0}, "dfmRules": {}, "processParams": {}, "charges": []}
        price = {"unit_price": 300.0, "total_price": 300.0, "shipping_price": 0.0, "calculatedPrice": 300.0,
                 "minimumApplied": False, "break_down": {"material_cost": 50.0, "machineTime_price": 80.0,
                                                         "support_cost": 0.0, "post_processing_cost": 150.0}}
        select = AsyncMock(return_value=dict(VOLTERRA))
        with patch("app.api.routes.pricing.db") as db, \
             patch("app.services.reference_cache.db") as ref_db, \
             patch("app.api.routes.pricing.storage_service.get_file_content", return_value=(content, None, 200)), \
             patch("app.api.routes.pricing.httpx.AsyncClient", return_value=FakeSlicer()), \
             patch("app.api.routes.pricing.calculate_price", return_value=price), \
             patch("app.api.routes.pricing.machine_selection.select_machine", new=select), \
             patch("app.services.dfm_engine.analyze_with_dfm_engine", new=AsyncMock(return_value={"printability_score": 0.9})), \
             patch("app.services.config.get_config", new=AsyncMock(return_value=config)):
            db.uploadedfile.find_unique = AsyncMock(return_value=uploaded_file)
            db.uploadedfile.update = AsyncMock()
            db.quotelineitem.create = AsyncMock(return_value=MagicMock(id=str(uuid.uuid4())))
            ref_db.process.find_many = AsyncMock(return_value=[process])
            ref_db.material.find_many = AsyncMock(return_value=[ultem])
            ref_db.precisionoption.find_many = AsyncMock(return_value=[])
            ref_db.parameterset.find_many = AsyncMock(return_value=[])
            ref_db.machinematerial.find_many = AsyncMock(return_value=[])
            ref_db.machine.find_many = AsyncMock(return_value=[])  # select_machine itself is mocked
            for key in ("materials", "processes", "precision_options", "parameter_sets", "machines", "machine_materials"):
                reference_cache.invalidate(key)
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
                res = await client.post("/api/pricing/calculate", json={
                    "uploadedFileId": uploaded_file.id,
                    "config": {"processId": "proc-fdm", "materialId": "mat-ultem", "quantity": 1, "infillPercent": 20.0},
                })
        for key in ("materials", "processes", "precision_options", "parameter_sets", "machines", "machine_materials"):
            reference_cache.invalidate(key)
        return res, select, sent

    async def test_first_calculate_reads_the_size_from_the_file(self):
        res, select, sent = await self._calculate(stored_bbox=None, content=_stl([23.7, 17.3, 11.1]))

        self.assertEqual(res.status_code, 200, res.text)
        select.assert_awaited_once()
        self.assertEqual(select.await_args.kwargs["bounding_box"], [23.7, 17.3, 11.1])
        # Sliced on the machine that can print it, not the julia_250 default.
        self.assertEqual(sent.get("printerId"), "volterra_300_alf")

    async def test_a_stored_size_is_used_as_before(self):
        res, select, sent = await self._calculate(stored_bbox=[50.0, 40.0, 30.0], content=_stl([23.7, 17.3, 11.1]))

        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(select.await_args.kwargs["bounding_box"], [50.0, 40.0, 30.0])
        self.assertEqual(sent.get("printerId"), "volterra_300_alf")


if __name__ == "__main__":
    unittest.main()
