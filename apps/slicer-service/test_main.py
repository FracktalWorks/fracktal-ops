"""
Slicer Service — main.py endpoint tests
==========================================
Covers the request-handling-layer fixes: .3mf rejection (415, not a raw
400/500), the general post-slice near-zero sanity check, the startup
temp-file cleanup sweep, and (as an integration-level check) that a slow
slice no longer blocks /health.

slice_object() itself is always mocked here — it's a real subprocess call
against the vendored CuraEngine binary, which isn't available in this
dev/test environment (and shouldn't be needed to test main.py's own
request-handling logic). Geometry loading (load_mesh/analyze_geometry_from_mesh)
is NOT mocked — it runs for real against test_box.stl, a small real STL
already checked into this directory for exactly this purpose.
"""

import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main

TEST_STL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_box.stl")

_HEALTHY_LOG_OUTPUT = "Print time (s): 3600\nFilament (mm^3): 5000.0\n"
_NEAR_ZERO_LOG_OUTPUT = "Print time (s): 0\nFilament (mm^3): 0\n"


def _fake_slice_result(log_output: str) -> dict:
    return {
        # Deliberately a path that doesn't exist -- parse_print_statistics
        # handles a missing gcode file gracefully (falls back to stdout-only
        # parsing), and main.py's cleanup ("if os.path.exists(...)") is a
        # no-op for a path that was never created, so this never touches
        # anything on disk.
        "gcodePath": os.path.join(tempfile.gettempdir(), "slicer_gcode_test_missing_ok.gcode"),
        "logOutput": log_output,
        "command": "fake command",
    }


class TestAnalyzeFileValidation(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def test_3mf_upload_returns_415_not_a_raw_400_or_500(self):
        """Both file pickers list .3mf as accepted and apps/backend stores it
        successfully, but real 3MF->STL conversion doesn't exist here --
        this must be a clean, distinctly-typed 415 apps/backend's pricing
        endpoint can recognize, not the generic 400 (which upstream turns
        into an unconditional 500)."""
        files = {"file": ("part.3mf", b"fake 3mf bytes", "application/octet-stream")}
        resp = self.client.post("/analyze", files=files)
        self.assertEqual(resp.status_code, 415)
        self.assertIn("3MF", resp.json()["detail"])

    def test_non_stl_non_3mf_extension_still_returns_400(self):
        """Every other unsupported extension keeps the original, generic
        400 -- only .3mf gets the special-cased 415."""
        files = {"file": ("part.obj", b"fake obj bytes", "application/octet-stream")}
        resp = self.client.post("/analyze", files=files)
        self.assertEqual(resp.status_code, 400)


class TestHealthCheck(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def test_health_ok_when_configured_binary_exists(self):
        # Production runs /app/bin/CuraEngine, which is not on PATH, so the
        # check must look at the configured path and ignore PATH entirely.
        with patch("main.CURA_ENGINE_BIN", sys.executable), patch.dict(os.environ, {"PATH": ""}):
            resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "ok")

    def test_health_503_when_configured_binary_missing(self):
        with patch("main.CURA_ENGINE_BIN", os.path.join(tempfile.gettempdir(), "no-such-CuraEngine")):
            resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json()["detail"]["status"], "unhealthy")


class TestPostSliceSanityCheck(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def _post_real_stl(self):
        with open(TEST_STL_PATH, "rb") as fh:
            stl_bytes = fh.read()
        files = {"file": ("test_box.stl", stl_bytes, "application/octet-stream")}
        return self.client.post("/analyze", files=files)

    def test_near_zero_slice_output_returns_a_clear_error_not_200(self):
        """Regression coverage for the general form of the fix: ANY cause of
        CuraEngine 'succeeding' (exit 0) on near-zero geometry must be
        caught, not just the one specific rotated-mesh trigger that's
        already fixed elsewhere."""
        with patch("main.slice_object", return_value=_fake_slice_result(_NEAR_ZERO_LOG_OUTPUT)):
            resp = self._post_real_stl()
        self.assertEqual(resp.status_code, 422)
        detail = resp.json()["detail"]
        self.assertIn("near-zero", detail)

    def test_healthy_slice_output_returns_200(self):
        """Sanity check on the sanity check: a normal, non-trivial slice
        result must NOT be flagged."""
        with patch("main.slice_object", return_value=_fake_slice_result(_HEALTHY_LOG_OUTPUT)) as mock_slice:
            resp = self._post_real_stl()
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["slicer"]["printTimeSeconds"], 3600)
        self.assertGreater(body["geometry"]["volumeMm3"], 0)
        # The mesh loaded once by main.py must be threaded through to
        # slice_object() (task: _rotate_stl reuse), not just the raw path.
        mock_slice.assert_called_once()
        call_args = mock_slice.call_args
        self.assertIsNotNone(call_args.args[2] if len(call_args.args) > 2 else call_args.kwargs.get("mesh"))


class TestSliceOffloadedToThreadpool(unittest.TestCase):
    """
    slice_object() is a genuinely blocking, synchronous subprocess.run()
    call. It must be offloaded (asyncio.to_thread) so the event loop --
    and /health -- stays responsive for the full slice duration, instead of
    the whole single-worker process going dark (previously indistinguishable
    from a hang to the hosting platform's own health check).
    """

    def setUp(self):
        self.client = TestClient(main.app)

    def test_slice_object_runs_on_a_worker_thread_not_the_caller(self):
        """Deterministic proof of the offload itself: slice_object() must
        execute on a different thread than whatever thread issued the
        request (asyncio.to_thread's whole mechanism), not just 'behave
        the same but slower'."""
        caller_thread_name = threading.current_thread().name
        recorded = {}

        def recording_slice_object(stl_path, config, mesh=None):
            recorded["thread_name"] = threading.current_thread().name
            return _fake_slice_result(_HEALTHY_LOG_OUTPUT)

        with open(TEST_STL_PATH, "rb") as fh:
            stl_bytes = fh.read()
        files = {"file": ("test_box.stl", stl_bytes, "application/octet-stream")}

        with patch("main.slice_object", side_effect=recording_slice_object):
            resp = self.client.post("/analyze", files=files)

        self.assertEqual(resp.status_code, 200)
        self.assertIn("thread_name", recorded, "slice_object was never called")
        self.assertNotEqual(
            recorded["thread_name"], caller_thread_name,
            "slice_object() ran on the caller's own thread -- asyncio.to_thread offload isn't happening",
        )

    def test_health_stays_responsive_during_a_slow_slice(self):
        """Integration-level check: /health must respond promptly even
        while a slow /analyze request is genuinely in flight, proving the
        event loop isn't starved for the slice's duration."""
        slice_started = threading.Event()

        def slow_slice_object(stl_path, config, mesh=None):
            slice_started.set()
            time.sleep(1.5)
            return _fake_slice_result(_HEALTHY_LOG_OUTPUT)

        with open(TEST_STL_PATH, "rb") as fh:
            stl_bytes = fh.read()
        files = {"file": ("test_box.stl", stl_bytes, "application/octet-stream")}

        results = {}

        def do_analyze():
            with patch("main.slice_object", side_effect=slow_slice_object), patch("main.CURA_ENGINE_BIN", sys.executable):
                results["resp"] = self.client.post("/analyze", files=files)

        t = threading.Thread(target=do_analyze)
        t.start()
        started = slice_started.wait(timeout=5)
        self.assertTrue(started, "slice never started within 5s")
        time.sleep(0.1)  # let the offloaded call actually be mid-sleep

        start = time.monotonic()
        health_resp = self.client.get("/health")
        elapsed = time.monotonic() - start

        t.join(timeout=5)

        self.assertEqual(health_resp.status_code, 200)
        self.assertLess(
            elapsed, 1.0,
            "/health took too long to respond while a slice was in flight -- "
            "the event loop may still be blocked",
        )
        self.assertEqual(results.get("resp").status_code, 200)


class TestMeshComplexityPreGate(unittest.TestCase):
    """
    FC-2 / issue #219 (and the mesh-complexity half of issue #203):
    a pathological mesh must be rejected with a clear 4xx BEFORE
    slice_object() (the real CuraEngine subprocess call) is ever invoked --
    not merely handled if/when CuraEngine itself times out or crashes.

    Patches main.analyze_geometry_from_mesh() to return a crafted geometry
    dict (real trimesh geometry loading of test_box.stl still happens --
    only the returned analysis is swapped) so this doesn't need an actual
    multi-million-triangle STL file on disk to exercise the hard ceiling.
    """

    def setUp(self):
        self.client = TestClient(main.app)

    def _post_real_stl(self):
        with open(TEST_STL_PATH, "rb") as fh:
            stl_bytes = fh.read()
        files = {"file": ("test_box.stl", stl_bytes, "application/octet-stream")}
        return self.client.post("/analyze", files=files)

    def test_mesh_under_threshold_and_watertight_is_not_rejected_by_pre_gate(self):
        """Sanity check on the gate itself: an ordinary, small, watertight
        mesh must sail through to slice_object() -- the pre-gate must only
        ever reject genuinely pathological meshes, never a normal one."""
        fake_geometry = {
            "volumeMm3": 1000.0,
            "surfaceAreaMm2": 600.0,
            "boundingBox": [10.0, 10.0, 10.0],
            "triangleCount": 5_000,
            "isManifold": True,
        }
        with patch("main.analyze_geometry_from_mesh", return_value=fake_geometry), \
             patch("main.slice_object", return_value=_fake_slice_result(_HEALTHY_LOG_OUTPUT)) as mock_slice:
            resp = self._post_real_stl()
        self.assertEqual(resp.status_code, 200)
        mock_slice.assert_called_once()

    def test_mesh_over_hard_triangle_ceiling_is_rejected_before_slicing(self):
        """A mesh over the hard triangle ceiling (regardless of
        watertightness) must be rejected with a clear 4xx, and
        slice_object() -- the real CuraEngine subprocess call -- must never
        be invoked."""
        fake_geometry = {
            "volumeMm3": 1000.0,
            "surfaceAreaMm2": 600.0,
            "boundingBox": [10.0, 10.0, 10.0],
            "triangleCount": 5_000_000,  # well above MAX_TRIANGLE_COUNT
            "isManifold": True,
        }
        with patch("main.analyze_geometry_from_mesh", return_value=fake_geometry), \
             patch("main.slice_object") as mock_slice:
            resp = self._post_real_stl()
        self.assertEqual(resp.status_code, 422)
        self.assertIn("triangles", resp.json()["detail"])
        mock_slice.assert_not_called()

    def test_large_non_watertight_mesh_is_rejected_before_slicing(self):
        """A non-watertight mesh above the (lower) non-watertight threshold
        must be rejected before ever reaching CuraEngine -- this is the
        exact pathological shape measured in
        docs/FDM-COSTING-RESEARCH.md §3.1 (a 43k-triangle dirty mesh taking
        50-83s in CuraEngine's contour-stitch phase)."""
        fake_geometry = {
            "volumeMm3": 1000.0,
            "surfaceAreaMm2": 600.0,
            "boundingBox": [10.0, 10.0, 10.0],
            "triangleCount": 43_368,
            "isManifold": False,
        }
        with patch("main.analyze_geometry_from_mesh", return_value=fake_geometry), \
             patch("main.slice_object") as mock_slice:
            resp = self._post_real_stl()
        self.assertEqual(resp.status_code, 422)
        detail = resp.json()["detail"]
        self.assertIn("not watertight", detail)
        mock_slice.assert_not_called()


class TestStartupTempFileCleanup(unittest.TestCase):
    """
    Every cleanup path in this service lives in try/finally, which never
    runs on a hard crash (SIGKILL/OOM). This sweep runs once at process
    startup to clean up debris a prior crashed instance left behind.
    """

    def test_old_matching_files_are_removed_new_ones_and_unrelated_files_survive(self):
        tmp_dir = tempfile.gettempdir()
        old_path = os.path.join(tmp_dir, "slicer_upload_cleanup_test_old.stl")
        new_path = os.path.join(tmp_dir, "slicer_upload_cleanup_test_new.stl")
        unrelated_path = os.path.join(tmp_dir, "totally_unrelated_cleanup_test_file.stl")

        for p in (old_path, new_path, unrelated_path):
            with open(p, "w") as f:
                f.write("x")

        old_time = time.time() - 3600  # 1 hour old, well past any threshold used here
        os.utime(old_path, (old_time, old_time))

        try:
            main._cleanup_stale_temp_files(max_age_seconds=600)
            self.assertFalse(
                os.path.exists(old_path),
                "an old file matching this service's own temp-file naming should be swept",
            )
            self.assertTrue(
                os.path.exists(new_path),
                "a fresh matching file must survive -- it could belong to a request that's actually in flight",
            )
            self.assertTrue(
                os.path.exists(unrelated_path),
                "a filename that doesn't match this service's own prefixes must never be touched",
            )
        finally:
            for p in (old_path, new_path, unrelated_path):
                if os.path.exists(p):
                    os.remove(p)

    def test_no_matching_files_is_a_silent_no_op(self):
        """Must not raise/log spuriously when there's nothing to clean up."""
        try:
            main._cleanup_stale_temp_files(max_age_seconds=600)
        except Exception as e:  # pragma: no cover - failure path
            self.fail(f"_cleanup_stale_temp_files raised unexpectedly: {e}")


class TestSupportComplexityIntegration(unittest.TestCase):
    """
    Integration tests for issue #232 support-complexity guard in main.py.
    Verifies behavior in provisional, shadow, normal, timeout, and logging scenarios.
    """

    def setUp(self):
        self.client = TestClient(main.app)

    @classmethod
    def setUpClass(cls):
        import trimesh
        import numpy as np
        m = trimesh.creation.icosphere(subdivisions=6, radius=40)
        np.random.seed(42)
        m.vertices += np.random.normal(0, 1.0, m.vertices.shape)
        cls.noisy_82k_bytes = m.export(file_type="stl")

    def test_high_confidence_risky_geometry_in_provisional_mode_skips_cura_and_returns_422(self):
        """1. High-confidence risky geometry in provisional mode: CuraEngine is not invoked, 422 returned."""
        files = {"file": ("noisy_82k.stl", self.noisy_82k_bytes, "application/octet-stream")}
        data = {"supportEnabled": "true"}

        with patch.dict(os.environ, {"SUPPORT_COMPLEXITY_MODE": "provisional"}):
            with patch("main.slice_object") as mock_slice:
                resp = self.client.post("/analyze", files=files, data=data)

        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.headers.get("X-Slicer-Decision"), "provisional")
        self.assertEqual(resp.headers.get("X-Slicer-Reason"), "support_complexity")
        self.assertIn("needs a manual review", resp.json()["detail"])
        # CuraEngine must NOT be invoked
        mock_slice.assert_not_called()

    def test_shadow_mode_invokes_cura_and_logs_metrics(self):
        """2. Shadow mode: CuraEngine is invoked, response is 200, telemetry is emitted."""
        files = {"file": ("noisy_82k.stl", self.noisy_82k_bytes, "application/octet-stream")}
        data = {"supportEnabled": "true"}

        with patch.dict(os.environ, {"SUPPORT_COMPLEXITY_MODE": "shadow"}):
            with patch("main.slice_object", return_value=_fake_slice_result(_HEALTHY_LOG_OUTPUT)) as mock_slice:
                with self.assertLogs("uvicorn", level="INFO") as logs:
                    resp = self.client.post(
                        "/analyze", files=files, data=data, headers={"x-request-id": "req-shadow-test-1"}
                    )

        self.assertEqual(resp.status_code, 200)
        mock_slice.assert_called_once()

        # Telemetry assertions
        shadow_lines = [m for m in logs.output if "support_complexity_shadow_metric" in m]
        self.assertTrue(len(shadow_lines) > 0, "support_complexity_shadow_metric not logged")

        eval_lines = [m for m in logs.output if "support_complexity_evaluation" in m]
        self.assertTrue(len(eval_lines) > 0, "support_complexity_evaluation not logged")
        self.assertIn("request_id=req-shadow-test-1", eval_lines[0])
        self.assertIn("triangles=81920", eval_lines[0])
        self.assertIn("decision=provisional", eval_lines[0])
        self.assertIn("mode=shadow", eval_lines[0])

        outcome_lines = [m for m in logs.output if "support_complexity_outcome" in m]
        self.assertTrue(len(outcome_lines) > 0, "support_complexity_outcome not logged")
        self.assertIn("outcome=exact_slice", outcome_lines[0])
        self.assertIn("cura_invoked=True", outcome_lines[0])

    def test_normal_geometry_invokes_cura_once(self):
        """3. Normal geometry: CuraEngine invoked once and slices normally in provisional mode."""
        with open(TEST_STL_PATH, "rb") as fh:
            stl_bytes = fh.read()
        files = {"file": ("test_box.stl", stl_bytes, "application/octet-stream")}
        data = {"supportEnabled": "true"}

        with patch.dict(os.environ, {"SUPPORT_COMPLEXITY_MODE": "provisional"}):
            with patch("main.slice_object", return_value=_fake_slice_result(_HEALTHY_LOG_OUTPUT)) as mock_slice:
                resp = self.client.post("/analyze", files=files, data=data)

        self.assertEqual(resp.status_code, 200)
        mock_slice.assert_called_once()

    def test_cura_timeout_path_records_outcome_and_preserves_504(self):
        """4. CuraEngine timeout: preserves 504 status and logs outcome=timeout."""
        with open(TEST_STL_PATH, "rb") as fh:
            stl_bytes = fh.read()
        files = {"file": ("test_box.stl", stl_bytes, "application/octet-stream")}
        data = {"supportEnabled": "true"}

        from fastapi import HTTPException
        timeout_exc = HTTPException(status_code=504, detail="CuraEngine did not finish within 180s")
        with patch("main.slice_object", side_effect=timeout_exc):
            with self.assertLogs("uvicorn", level="INFO") as logs:
                resp = self.client.post(
                    "/analyze", files=files, data=data, headers={"x-request-id": "req-timeout-test"}
                )

        self.assertEqual(resp.status_code, 504)
        outcome_lines = [m for m in logs.output if "support_complexity_outcome" in m]
        self.assertTrue(len(outcome_lines) > 0, "support_complexity_outcome not logged on timeout")
        self.assertIn("outcome=timeout", outcome_lines[0])
        self.assertIn("request_id=req-timeout-test", outcome_lines[0])

    def test_logging_reaches_production_logger_with_all_core_metrics(self):
        """5 & 6. Logging and API contract: structured values render in log string on uvicorn logger."""
        self.assertEqual(main.logger.name, "uvicorn")
        files = {"file": ("noisy_82k.stl", self.noisy_82k_bytes, "application/octet-stream")}
        data = {"supportEnabled": "true"}

        with patch.dict(os.environ, {"SUPPORT_COMPLEXITY_MODE": "provisional"}):
            with self.assertLogs("uvicorn", level="INFO") as logs:
                resp = self.client.post(
                    "/analyze", files=files, data=data, headers={"x-request-id": "req-contract-test"}
                )

        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.headers.get("X-Slicer-Decision"), "provisional")
        self.assertEqual(resp.headers.get("X-Slicer-Reason"), "support_complexity")

        # Verify outcome log line format
        outcome_line = [m for m in logs.output if "support_complexity_outcome" in m][0]
        self.assertIn("request_id=req-contract-test", outcome_line)
        self.assertIn("decision=provisional", outcome_line)
        self.assertIn("outcome=provisional", outcome_line)
        self.assertIn("cura_invoked=False", outcome_line)
        self.assertIn("score=", outcome_line)
        self.assertIn("triangles=81920", outcome_line)


if __name__ == "__main__":
    unittest.main()
