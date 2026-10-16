"""2026-10-16 DB review: the customer page sent precisionId '2', which matched
no PrecisionOption label, so every quote was priced with no precision (default
0.2 mm, multiplier 1.0) and order items never showed one."""
import unittest
from types import SimpleNamespace

from app.services.precision import normalize_precision_ref, resolve_precision

OPTIONS = [
    SimpleNamespace(id="5bab53f5-af6d-4bad-8e5e-6b558d04f132", label="Draft", layerHeightMm=0.3, multiplier=0.85),
    SimpleNamespace(id="f51b1f51-0c6d-467f-b65c-da4dbbd262bc", label="High", layerHeightMm=0.12, multiplier=1.4),
    SimpleNamespace(id="9d19aea8-39b0-40d0-9433-862b4a06e8d4", label="Standard", layerHeightMm=0.2, multiplier=1.0),
]


class Precision(unittest.TestCase):
    def test_option_id_label_and_legacy_codes(self):
        self.assertEqual(resolve_precision(OPTIONS, "f51b1f51-0c6d-467f-b65c-da4dbbd262bc").label, "High")
        self.assertEqual(resolve_precision(OPTIONS, "standard").label, "Standard")
        self.assertEqual(resolve_precision(OPTIONS, "1").label, "Draft")
        self.assertEqual(resolve_precision(OPTIONS, "2").label, "Standard")
        self.assertEqual(resolve_precision(OPTIONS, " 3 ").label, "High")

    def test_unknown_or_missing(self):
        self.assertIsNone(resolve_precision(OPTIONS, "9"))
        self.assertIsNone(resolve_precision(OPTIONS, None))
        self.assertIsNone(normalize_precision_ref(""))


if __name__ == "__main__":
    unittest.main()


class PricingUsesTheChosenPrecision(unittest.IsolatedAsyncioTestCase):
    async def _slicer_form(self, precision_id):
        import os
        os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, MagicMock, patch
        from fastapi import HTTPException
        from app.api.routes.pricing import PriceRequest, calculate_price_endpoint

        async def no_limit(self, request):
            return None
        stop = MagicMock(status_code=422)
        stop.json.return_value = {"detail": "stop here"}
        post = AsyncMock(return_value=stop)
        with ExitStack() as s:
            db = s.enter_context(patch("app.api.routes.pricing.db"))
            f = MagicMock(id="00000000-0000-0000-0000-000000000001", originalName="p.stl", geometryHash="h",
                          boundingBoxX=None, boundingBoxY=None, boundingBoxZ=None, fileUrl="gs://b/p.stl")
            db.uploadedfile.find_first = AsyncMock(return_value=f)
            db.uploadedfile.find_unique = AsyncMock(return_value=f)
            cfg = MagicMock(processes=[MagicMock(id="proc-1", family="FDM")],
                            materials=[MagicMock(id="mat-1", name="PLA", slicerMaterialKey="pla", family="FDM", densityGramsPerCm3=1.24)])
            s.enter_context(patch("app.services.config.get_config", AsyncMock(return_value=cfg)))
            s.enter_context(patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=no_limit))
            rc = "app.api.routes.pricing.reference_cache."
            s.enter_context(patch(rc + "get_active_processes", AsyncMock(return_value=cfg.processes)))
            s.enter_context(patch(rc + "get_active_materials", AsyncMock(return_value=cfg.materials)))
            s.enter_context(patch(rc + "get_active_precision_options", AsyncMock(return_value=OPTIONS)))
            for name in ("get_active_machine_materials", "get_active_parameter_sets"):
                s.enter_context(patch(rc + name, AsyncMock(return_value=[])))
            s.enter_context(patch("app.api.routes.pricing.run_in_threadpool", AsyncMock(return_value=(b"solid", None, 200))))
            s.enter_context(patch("app.services.dfm_engine.analyze_with_dfm_engine", AsyncMock(return_value={})))
            s.enter_context(patch("httpx.AsyncClient.post", post))
            req = PriceRequest(uploadedFileId="00000000-0000-0000-0000-000000000001",
                               config={"materialId": "mat-1", "processId": "proc-1", "precisionId": precision_id})
            with self.assertRaises(HTTPException):
                await calculate_price_endpoint(req, current_user=None)
        return post.await_args.kwargs["data"]

    async def test_high_by_id_slices_at_its_layer_height(self):
        form = await self._slicer_form("f51b1f51-0c6d-467f-b65c-da4dbbd262bc")
        self.assertEqual(form["layerHeight"], "0.12")

    async def test_a_legacy_code_from_an_old_tab_still_resolves(self):
        self.assertEqual((await self._slicer_form("1"))["layerHeight"], "0.3")
