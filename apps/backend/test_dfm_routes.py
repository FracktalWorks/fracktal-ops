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

if __name__ == "__main__":
    unittest.main()

