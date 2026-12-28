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

    @patch("app.api.routes.dfm.analyze_raw_with_dfm_engine")
    def test_dfm_analyze_route_uses_db_rules_for_cache_and_score_parity(self, mock_analyze):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        mock_analyze.return_value = {"score": 64, "checks": []}
        fake_cfg = {
            "settings": {},
            "processParams": {},
            "dfmRules": {
                "fdm": [
                    {"check": "overhang", "threshold": 50.0, "materialId": "mat-pla", "processId": "proc-fdm"},
                    {"check": "thin_wall", "threshold": 0.8, "materialId": "mat-pla", "processId": "proc-fdm"},
                    {"check": "trapped_volume", "threshold": 900.0, "materialId": None, "processId": None},
                    {"check": "powder_escape", "threshold": 2.5, "materialId": None, "processId": None},
                ]
            },
            "charges": [],
        }
        fake_mats = [SimpleNamespace(id="mat-pla", name="PLA", slicerMaterialKey="pla", processId="proc-fdm")]
        fake_db = SimpleNamespace(
            is_connected=lambda: True,
            material=SimpleNamespace(find_many=AsyncMock(return_value=fake_mats)),
        )

        with patch("app.services.config.get_config", new=AsyncMock(return_value=fake_cfg)), \
             patch("app.api.core.db.db", fake_db):
            response = client.post(
                "/api/dfm/analyze",
                data={"raw": "true", "materialKey": "pla", "processFamily": "fdm", "autoOrient": "true"},
                files={"file": ("top.stl", b"solid test\nendsolid test\n", "application/octet-stream")},
            )

        self.assertEqual(response.status_code, 200)
        args, kwargs = mock_analyze.call_args
        self.assertEqual(args[3], 50.0)
        self.assertEqual(args[4], 0.8)
        self.assertEqual(kwargs.get("trapped_volume_limit"), 900.0)
        self.assertEqual(kwargs.get("powder_escape_limit"), 2.5)
        self.assertEqual(kwargs.get("material_key"), "pla")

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


