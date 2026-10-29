"""#340: one DFM engine run per unique (file, material, process, pose,
thresholds). The part card's report (leaving the material step) and the
/pricing/calculate that follows share it, and so do recalculations after a
quantity or colour change. Mocked HTTP, no network.
"""
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.services import dfm_engine  # noqa: E402
from app.services.dfm_engine import (  # noqa: E402
    analyze_raw_with_dfm_engine,
    analyze_with_dfm_engine,
    clear_dfm_cache,
)

STL = b"solid part\nendsolid part\n"


def _report(score=88):
    return {
        "score": score,
        "checks": [{"name": "Overhang", "verdict": "pass", "detail": "ok"}],
        "mesh_integrity": {"is_manifold": True},
        "wall_thickness": {"thin_wall_percentage": 0.0},
        "overhang": {"overhang_percentage": 0.0},
        "cavity": {"total_trapped_volume_mm3": 0.0},
        "recommendations": [],
        "process_family": "fdm",
        "fdm_approximation_note": None,
    }


def _ok(score=88):
    r = AsyncMock()
    r.status_code = 200
    r.json = MagicMock(return_value=_report(score))
    return r


class DfmCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        clear_dfm_cache()

    async def test_card_then_calculate_runs_the_engine_once(self):
        """The #340 scenario: the card asks (raw, with auto-orient, process
        'FDM'), then pricing asks (adapted, without auto-orient, process 'fdm',
        rotation None) for the same file and material."""
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())) as post:
            card = await analyze_raw_with_dfm_engine(
                STL, "part.stl", auto_orient=True, material_key="pla", process_family="FDM")
            priced = await analyze_with_dfm_engine(
                STL, "part.stl", "application/octet-stream", None, None, False,
                material_key="pla", process_family="fdm",
                rotation_x_deg=None, rotation_y_deg=None, rotation_z_deg=None)
        self.assertEqual(post.await_count, 1)
        self.assertEqual(card["score"], 88)
        self.assertIn("printability_score", priced)  # legacy shape for pricing

    async def test_recalculating_with_same_settings_reuses_the_report(self):
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())) as post:
            for _ in range(3):  # e.g. quantity 1 -> 5 -> 10
                await analyze_with_dfm_engine(STL, "part.stl", material_key="pla", process_family="fdm")
        self.assertEqual(post.await_count, 1)

    async def test_a_different_material_runs_again(self):
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())) as post:
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla", process_family="fdm")
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="tpu", process_family="fdm")
        self.assertEqual(post.await_count, 2)

    async def test_a_different_pose_or_admin_threshold_runs_again(self):
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())) as post:
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla")
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla", rotation_x_deg=90.0)
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla", overhang_threshold=40.0)
        self.assertEqual(post.await_count, 3)

    async def test_a_report_without_auto_orient_does_not_answer_the_card(self):
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())) as post:
            await analyze_raw_with_dfm_engine(STL, "part.stl", auto_orient=False, material_key="pla")
            await analyze_raw_with_dfm_engine(STL, "part.stl", auto_orient=True, material_key="pla")
            await analyze_raw_with_dfm_engine(STL, "part.stl", auto_orient=False, material_key="pla")
        self.assertEqual(post.await_count, 2)  # third call reuses the auto-orient report

    async def test_failures_are_not_cached(self):
        bad = AsyncMock()
        bad.status_code = 503
        bad.json = MagicMock(return_value={"detail": "busy"})
        with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=[bad, _ok()])) as post, \
             patch.object(dfm_engine.DFM_SERVICE_BREAKER, "before_call"):
            with self.assertRaises(RuntimeError):
                await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla")
            report = await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla")
        self.assertEqual(post.await_count, 2)
        self.assertEqual(report["score"], 88)

    async def test_entries_expire(self):
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())) as post, \
             patch.object(dfm_engine.time, "monotonic", side_effect=[1000.0, 1000.0 + dfm_engine.DFM_CACHE_TTL_S + 1, 2000.0]):
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla")
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla")
        self.assertEqual(post.await_count, 2)

    async def test_callers_get_copies(self):
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())):
            first = await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla")
            first["checks"].append({"name": "Auto Orientation"})  # the card does this
            second = await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla")
        self.assertEqual(len(second["checks"]), 1)

    async def test_size_is_bounded(self):
        with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())), \
             patch.object(dfm_engine, "DFM_CACHE_MAX_ENTRIES", 3):
            for i in range(5):
                await analyze_raw_with_dfm_engine(STL, "part.stl", material_key=f"m{i}")
        self.assertEqual(len(dfm_engine._raw_report_cache), 3)


class DfmRouteForTheCardTests(unittest.TestCase):
    """/api/dfm/analyze with raw=true is what the part card now calls."""

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        from main import app
        cls.client = TestClient(app)
        cls._limit = patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=AsyncMock(return_value=None))
        cls._limit.start()

    @classmethod
    def tearDownClass(cls):
        cls._limit.stop()

    def _post(self, data):
        return self.client.post("/api/dfm/analyze", files={"file": ("part.stl", STL, "application/octet-stream")}, data=data)

    def test_raw_request_with_material_lets_dfm_resolve_thresholds(self):
        with patch("app.api.routes.dfm.analyze_raw_with_dfm_engine", new=AsyncMock(return_value=_report())) as raw:
            r = self._post({"raw": "true", "materialKey": "pla", "processFamily": "fdm", "rotationXDeg": "90"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["score"], 88)
        args, kwargs = raw.await_args
        self.assertIsNone(args[3])  # overhang threshold: resolved by DFM from the material
        self.assertIsNone(args[4])  # thin-wall limit
        self.assertEqual(kwargs["material_key"], "pla")
        self.assertEqual(kwargs["rotation_x_deg"], 90.0)

    def test_legacy_request_keeps_its_old_defaults_and_shape(self):
        with patch("app.api.routes.dfm.analyze_with_dfm_engine", new=AsyncMock(return_value={"printability_score": 0.9})) as legacy:
            r = self._post({})
        self.assertEqual(r.status_code, 200, r.text)
        args, _ = legacy.await_args
        self.assertEqual((args[3], args[4]), (45.0, 2.0))



class DfmServiceAuth(unittest.IsolatedAsyncioTestCase):
    """#456: the dfm service is being made private, like the slicer, so the
    backend sends its Cloud Run identity token with every call."""

    def setUp(self):
        clear_dfm_cache()

    async def test_sends_the_identity_token_for_the_dfm_service(self):
        with patch.dict(os.environ, {"DFM_SERVICE_URL": "https://dfm.example.run.app"}), \
             patch("app.services.dfm_engine.get_cloud_run_identity_token", return_value="id-token") as token, \
             patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())) as post:
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="pla")
        token.assert_called_with("https://dfm.example.run.app")
        self.assertEqual(post.await_args.kwargs["headers"]["Authorization"], "Bearer id-token")

    async def test_no_token_off_cloud_run(self):
        with patch("app.services.dfm_engine.get_cloud_run_identity_token", return_value=None), \
             patch("httpx.AsyncClient.post", new=AsyncMock(return_value=_ok())) as post:
            await analyze_raw_with_dfm_engine(STL, "part.stl", material_key="abs")
        self.assertNotIn("Authorization", post.await_args.kwargs["headers"])


if __name__ == "__main__":
    unittest.main()
