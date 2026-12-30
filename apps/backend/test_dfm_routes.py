import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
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

client = TestClient(app)

class TestDfmRoutes(unittest.TestCase):
    @patch("app.api.routes.dfm.analyze_with_dfm_engine")
    def test_dfm_analyze_route_passes_process_family(self, mock_analyze):
        # Setup mock to return a valid legacy shape
        mock_analyze.return_value = {
            "score": 100,
            "manifold": {"is_manifold": True},
            "thin_wall": {"thin_wall_percentage": 0.0},
            "overhang": {"overhang_percentage": 0.0},
            "cavity": {"total_trapped_volume_mm3": 0.0},
            "recommendations": [],
            "process_family": "sls",
            "fdm_approximation_note": "Note"
        }
        
        # We must mock FastAPI's dependency or just use the test client directly
        response = client.post(
            "/api/dfm/analyze",
            data={"processFamily": "sls"},
            files={"file": ("dummy.stl", b"dummy", "application/octet-stream")},
        )
        
        self.assertEqual(response.status_code, 200)
        mock_analyze.assert_called_once()
        
        # Check the kwargs passed to analyze_with_dfm_engine
        _, kwargs = mock_analyze.call_args
        self.assertEqual(kwargs.get("process_family"), "sls")

    def _post_with_catalog(self, data, materials, rules):
        """POST /api/dfm/analyze (raw) against a fake catalog and DfmRules;
        returns (response, the args analyze was called with)."""
        from datetime import datetime
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from prisma.enums import ProcessFamily
        from app.services import reference_cache

        cfg = {"settings": {}, "processParams": {}, "dfmRules": {"fdm": rules}, "charges": []}
        process = SimpleNamespace(id="proc-fdm", name="FDM", family=ProcessFamily.fdm, createdAt=datetime(2026, 1, 1))
        ref_db = SimpleNamespace(
            material=SimpleNamespace(find_many=AsyncMock(return_value=materials)),
            process=SimpleNamespace(find_many=AsyncMock(return_value=[process])),
        )
        reference_cache.invalidate()
        try:
            with patch("app.api.routes.dfm.analyze_raw_with_dfm_engine",
                       new=AsyncMock(return_value={"score": 64, "checks": []})) as analyze, \
                 patch("app.services.config.get_config", new=AsyncMock(return_value=cfg)), \
                 patch("app.services.reference_cache.db", ref_db):
                response = client.post(
                    "/api/dfm/analyze",
                    data={"raw": "true", "processFamily": "fdm", "autoOrient": "true", **data},
                    files={"file": ("top.stl", b"solid test\nendsolid test\n", "application/octet-stream")},
                )
        finally:
            reference_cache.invalidate()
        return response, analyze.await_args

    def test_dfm_analyze_route_uses_the_materials_db_rules(self):
        from types import SimpleNamespace
        rules = [
            {"check": "overhang", "threshold": 50.0, "materialId": "mat-pla", "processId": "proc-fdm"},
            {"check": "thin_wall", "threshold": 0.8, "materialId": "mat-pla", "processId": "proc-fdm"},
            {"check": "trapped_volume", "threshold": 900.0, "materialId": None, "processId": None},
            {"check": "powder_escape", "threshold": 2.5, "materialId": None, "processId": None},
        ]
        mats = [SimpleNamespace(id="mat-pla", name="PLA", slicerMaterialKey="pla")]
        response, (args, kwargs) = self._post_with_catalog({"materialKey": "pla"}, mats, rules)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(args[3], 50.0)
        self.assertEqual(args[4], 0.8)
        self.assertEqual(kwargs.get("trapped_volume_limit"), 900.0)
        self.assertEqual(kwargs.get("powder_escape_limit"), 2.5)
        self.assertEqual(kwargs.get("material_key"), "pla")

    def test_dfm_analyze_route_prefers_material_id_over_a_shared_slicer_key(self):
        # Two materials slice as "pla"; pricing resolves the one the customer
        # picked by its id, so the route must too, not the first "pla" row.
        from types import SimpleNamespace
        rules = [
            {"check": "overhang", "threshold": 50.0, "materialId": "mat-pla", "processId": None},
            {"check": "overhang", "threshold": 60.0, "materialId": "mat-pla-matte", "processId": None},
        ]
        mats = [
            SimpleNamespace(id="mat-pla", name="PLA", slicerMaterialKey="pla"),
            SimpleNamespace(id="mat-pla-matte", name="PLA Matte", slicerMaterialKey="pla"),
        ]
        response, (args, _) = self._post_with_catalog({"materialKey": "pla", "materialId": "mat-pla-matte"}, mats, rules)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(args[3], 60.0)

        # Without an id the slicer key still picks a material (older clients).
        response, (args, _) = self._post_with_catalog({"materialKey": "pla"}, mats, rules)
        self.assertEqual(args[3], 50.0)

    def test_dfm_analyze_route_falls_back_and_warns_when_the_db_lookup_fails(self):
        from unittest.mock import AsyncMock
        with patch("app.api.routes.dfm.analyze_raw_with_dfm_engine",
                   new=AsyncMock(return_value={"score": 64, "checks": []})) as analyze, \
             patch("app.services.reference_cache.get_active_materials",
                   new=AsyncMock(side_effect=RuntimeError("db down"))), \
             self.assertLogs("uvicorn", level="WARNING") as logs:
            response = client.post(
                "/api/dfm/analyze",
                data={"raw": "true", "materialKey": "pla", "materialId": "mat-pla", "processFamily": "fdm"},
                files={"file": ("top.stl", b"solid test\nendsolid test\n", "application/octet-stream")},
            )

        self.assertEqual(response.status_code, 200, response.text)
        # As on main: no explicit thresholds, apps/dfm resolves them from the material.
        args, kwargs = analyze.await_args
        self.assertIsNone(args[3])
        self.assertIsNone(args[4])
        self.assertIsNone(kwargs.get("trapped_volume_limit"))
        self.assertIsNone(kwargs.get("powder_escape_limit"))
        self.assertEqual(kwargs.get("material_key"), "pla")
        warning = "\n".join(logs.output)
        self.assertIn("DfmRule thresholds unavailable", warning)
        self.assertIn("mat-pla", warning)
        self.assertIn("RuntimeError", warning)
        self.assertNotIn("db down", warning)

    def test_dfm_analyze_route_without_a_material_sends_what_main_sent(self):
        from unittest.mock import AsyncMock
        with patch("app.api.routes.dfm.analyze_raw_with_dfm_engine",
                   new=AsyncMock(return_value={"score": 64, "checks": []})) as analyze, \
             patch("app.services.reference_cache.get_active_materials", new=AsyncMock()) as materials:
            response = client.post(
                "/api/dfm/analyze",
                data={"raw": "true", "processFamily": "fdm"},
                files={"file": ("top.stl", b"solid test\nendsolid test\n", "application/octet-stream")},
            )
        self.assertEqual(response.status_code, 200, response.text)
        args, kwargs = analyze.await_args
        self.assertEqual((args[3], args[4]), (45.0, 2.0))
        self.assertIsNone(kwargs.get("trapped_volume_limit"))
        self.assertIsNone(kwargs.get("powder_escape_limit"))
        materials.assert_not_awaited()

    @patch("app.api.routes.dfm.analyze_with_dfm_engine")
    def test_dfm_analyze_route_complexity_notice_returns_422(self, mock_analyze):
        from app.services.dfm_engine import DfmComplexityNotice
        mock_analyze.side_effect = DfmComplexityNotice("Mesh exceeds DFM limit", triangle_count=309223, limit=250000)

        response = client.post(
            "/api/dfm/analyze",
            files={"file": ("complex.stl", b"solid test\nendsolid test\n", "application/octet-stream")},
        )

        self.assertEqual(response.status_code, 422)
        data = response.json()
        self.assertIn("detail", data)
        detail = data["detail"]
        self.assertEqual(detail["code"], "DFM_TRIANGLE_LIMIT")
        self.assertEqual(detail["triangleCount"], 309223)
        self.assertEqual(detail["limit"], 250000)
        self.assertTrue(detail["requiresManualReview"])

    @patch("app.api.routes.dfm.analyze_with_dfm_engine")
    def test_dfm_analyze_route_runtime_error_returns_502_without_its_text(self, mock_analyze):
        # The engine's RuntimeError names the DFM service's address and can
        # carry its response body: logged, never sent.
        mock_analyze.side_effect = RuntimeError(
            "DFM service unreachable: http://internal-host:8006 refused"
        )

        with patch("app.api.core.errors.logger") as log:
            response = client.post(
                "/api/dfm/analyze",
                files={"file": ("error.stl", b"solid test\nendsolid test\n", "application/octet-stream")},
            )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["detail"],
            "Could not check this part for printing problems. Please try again.",
        )
        self.assertNotIn("internal-host", response.text)
        self.assertNotIn("8006", response.text)
        log.exception.assert_called_once()


class TestDfmEngineFailuresThroughTheRoute(unittest.TestCase):
    """The real dfm_engine call path, with only the HTTP client mocked: an
    engine 400 means the file itself can't be read (retrying can't help);
    anything else is a service fault."""

    def _post(self, response=None, error=None, breaker=None):
        from unittest.mock import AsyncMock, MagicMock
        import uuid

        http = AsyncMock()
        http.post = AsyncMock(return_value=response, side_effect=error)
        cm = AsyncMock()
        cm.__aenter__ = AsyncMock(return_value=http)
        cm.__aexit__ = AsyncMock(return_value=False)
        breaker = breaker or MagicMock()
        # Unique bytes per call, so the engine's report cache never answers.
        body = f"solid {uuid.uuid4().hex}\nfoo bar\nendsolid\n".encode()
        with patch("app.services.dfm_engine.httpx.AsyncClient", return_value=cm), \
             patch("app.services.dfm_engine.DFM_SERVICE_BREAKER", breaker), \
             patch("app.services.dfm_engine.get_cloud_run_identity_token", return_value=None):
            res = client.post(
                "/api/dfm/analyze",
                data={"raw": "true"},
                files={"file": ("part.stl", body, "application/octet-stream")},
            )
        return res, breaker

    @staticmethod
    def _engine_response(status_code, detail):
        from unittest.mock import MagicMock
        r = MagicMock(status_code=status_code, text=detail)
        r.json = MagicMock(return_value={"detail": detail})
        return r

    def test_an_unreadable_stl_is_a_400_with_a_fixed_message(self):
        res, breaker = self._post(self._engine_response(400, "Invalid or unparseable STL file."))
        self.assertEqual(res.status_code, 400)
        self.assertEqual(
            res.json()["detail"],
            "This file couldn't be read as an STL. Check that it's a valid STL and upload it again.",
        )
        # The service is up and rejecting this file: not a breaker failure.
        breaker.record_failure.assert_not_called()

    def test_an_engine_5xx_is_a_502_without_its_text(self):
        res, breaker = self._post(self._engine_response(500, "Traceback at /app/main.py line 9"))
        self.assertEqual(res.status_code, 502)
        self.assertEqual(
            res.json()["detail"],
            "Could not check this part for printing problems. Please try again.",
        )
        self.assertNotIn("/app/", res.text)
        breaker.record_failure.assert_called_once()

    def test_a_network_error_is_a_502_without_its_text(self):
        import httpx
        res, _ = self._post(error=httpx.ConnectError("http://internal-host:8006 refused"))
        self.assertEqual(res.status_code, 502)
        self.assertNotIn("internal-host", res.text)


if __name__ == "__main__":
    unittest.main()


