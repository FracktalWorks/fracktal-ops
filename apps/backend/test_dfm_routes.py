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


if __name__ == "__main__":
    unittest.main()


