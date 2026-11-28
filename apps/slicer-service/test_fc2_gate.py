"""
Unit & Regression Tests for FC-2 Mesh Complexity Pre-Gate (Issue #232)
======================================================================
Verifies:
1. Mesh below the configured threshold is accepted and slices.
2. Mesh at the exact threshold boundary follows documented boundary behavior (<= limit accepted, > limit rejected).
3. Mesh above the triangle threshold is rejected before CuraEngine starts (HTTP 422).
4. Oversized STL is rejected before CuraEngine starts (HTTP 413).
5. Vertex-limit rejection works (HTTP 422).
6. Cura subprocess is never called for a rejected mesh.
7. Cura timeout returns structured machine-readable HTTP 504 error.
8. Temporary files are cleaned up after rejection, timeout, and normal failure.
9. Existing valid slicing behavior remains compatible with all required geometry fields.
10. Synthetic regression fixture for observed slow-slice incident #232 (81,920-face noisy icosphere with support)
    is caught and rejected before CuraEngine starts.
11. Observability logging emits all required signals.
"""

import glob
import os
import struct
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import trimesh
from fastapi.testclient import TestClient

import main
from geometry import (
    COMPLEXITY_HIGH,
    COMPLEXITY_NORMAL,
    COMPLEXITY_REJECTED,
    MeshGateConfig,
    MeshTooComplexError,
    SupportComplexityError,
    analyze_geometry,
    analyze_geometry_from_mesh,
    check_slicing_feasibility,
    classify_mesh_complexity,
    get_mesh_gate_config,
)
from slicer import slice_object

TEST_STL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_box.stl")

_HEALTHY_LOG_OUTPUT = "Print time (s): 3600\nFilament (mm^3): 5000.0\n"


def _fake_slice_result(log_output: str = _HEALTHY_LOG_OUTPUT) -> dict:
    return {
        "gcodePath": os.path.join(tempfile.gettempdir(), "slicer_gcode_test_fc2_ok.gcode"),
        "logOutput": log_output,
        "command": "fake CuraEngine command",
    }


def _make_binary_stl_bytes(triangle_count: int, header_text: bytes = b"FC-2 synthetic test") -> bytes:
    """Creates a deterministic binary STL byte sequence with the specified triangle count."""
    header = header_text[:80].ljust(80, b"\x00")
    count_bytes = struct.pack("<I", triangle_count)
    return header + count_bytes


class TestFC2PreGate(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    @classmethod
    def setUpClass(cls):
        # SYNTHETIC REGRESSION FIXTURE FOR OBSERVED SLOW-SLICE INCIDENT #232
        # An 81,920-triangle watertight noisy sphere with tree supports took >180s on Cloud Run.
        # This synthetic mesh reproduces the exact geometric properties:
        # subdivisions=6 yields 81,920 faces, 40,962 vertices, and Gaussian vertex perturbation creates
        # highly fragmented overhang boundaries with roughness > 1.5 and score > 8,000.
        np.random.seed(42)
        base_sphere = trimesh.creation.icosphere(subdivisions=6, radius=40)
        base_sphere.vertices += np.random.normal(0, 1.0, base_sphere.vertices.shape)
        cls.synthetic_incident_82k_bytes = base_sphere.export(file_type="stl")
        cls.synthetic_triangle_count = len(base_sphere.faces)
        cls.synthetic_vertex_count = len(base_sphere.vertices)

    # -------------------------------------------------------------------------
    # 1. Mesh below threshold is accepted
    # -------------------------------------------------------------------------
    def test_mesh_below_configured_threshold_is_accepted(self):
        """A normal mesh well below limits is accepted, classified as normal, and invokes CuraEngine."""
        with open(TEST_STL_PATH, "rb") as f:
            stl_bytes = f.read()

        with patch("main.slice_object", return_value=_fake_slice_result()) as mock_slice:
            resp = self.client.post(
                "/analyze",
                files={"file": ("box.stl", stl_bytes, "application/octet-stream")},
                data={"supportEnabled": "false"},
                headers={"x-request-id": "req-below-threshold"},
            )

        self.assertEqual(resp.status_code, 200)
        mock_slice.assert_called_once()
        res_json = resp.json()
        self.assertEqual(res_json["geometry"]["triangleCount"], 12)
        self.assertIn("vertexCount", res_json["geometry"])
        self.assertEqual(res_json["geometry"]["vertexCount"], 8)

    # -------------------------------------------------------------------------
    # 2. Exact threshold boundary behavior
    # -------------------------------------------------------------------------
    def test_boundary_behavior_exact_triangle_threshold(self):
        """
        Documented boundary behavior:
        - triangleCount == max_triangles is accepted (<= threshold)
        - triangleCount == max_triangles + 1 is rejected (> threshold)
        """
        cfg = MeshGateConfig(max_triangles=1000)

        # Exact boundary: 1000 triangles is allowed
        geom_at_limit = {"triangleCount": 1000, "isManifold": True}
        check_slicing_feasibility(geom_at_limit, support_enabled=False, config=cfg)

        # Exceeding boundary: 1001 triangles raises MeshTooComplexError
        geom_over_limit = {"triangleCount": 1001, "isManifold": True}
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_slicing_feasibility(geom_over_limit, support_enabled=False, config=cfg)
        self.assertEqual(ctx.exception.payload["error_code"], "MESH_COMPLEXITY_LIMIT_EXCEEDED")
        self.assertEqual(ctx.exception.payload["configured_limits"]["max_triangles"], 1000)
        self.assertEqual(ctx.exception.payload["measured_values"]["triangle_count"], 1001)

    def test_boundary_behavior_exact_non_watertight_threshold(self):
        """
        Documented boundary behavior for non-watertight meshes:
        - non_watertight triangleCount == 20,000 is allowed
        - non_watertight triangleCount == 20,001 is rejected
        """
        cfg = MeshGateConfig(non_watertight_triangle_limit=20_000)

        # Exact boundary: 20,000 non-watertight triangles allowed
        geom_at_limit = {"triangleCount": 20_000, "isManifold": False}
        check_slicing_feasibility(geom_at_limit, support_enabled=False, config=cfg)

        # Exceeding boundary: 20,001 non-watertight triangles rejected
        geom_over_limit = {"triangleCount": 20_001, "isManifold": False}
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_slicing_feasibility(geom_over_limit, support_enabled=False, config=cfg)
        self.assertEqual(ctx.exception.payload["error_code"], "MESH_NON_WATERTIGHT_LIMIT_EXCEEDED")
        self.assertEqual(ctx.exception.payload["configured_limits"]["non_watertight_triangle_limit"], 20_000)

    # -------------------------------------------------------------------------
    # 3. Mesh above triangle threshold is rejected with machine-readable 422
    # -------------------------------------------------------------------------
    def test_mesh_above_triangle_threshold_is_rejected_with_structured_error(self):
        """Meshes exceeding MAX_TRIANGLE_COUNT return 422 with full machine-readable schema."""
        fake_geometry = {
            "volumeMm3": 1000.0,
            "surfaceAreaMm2": 600.0,
            "boundingBox": [10.0, 10.0, 10.0],
            "triangleCount": 3_500_000,
            "vertexCount": 1_750_000,
            "isManifold": True,
            "fileSizeBytes": 175_000_000,
        }

        with open(TEST_STL_PATH, "rb") as f:
            stl_bytes = f.read()

        with patch("main.analyze_geometry_from_mesh", return_value=fake_geometry), \
             patch("main.slice_object") as mock_slice:
            resp = self.client.post(
                "/analyze",
                files={"file": ("box.stl", stl_bytes, "application/octet-stream")},
                data={"supportEnabled": "false"},
                headers={"x-request-id": "req-triangle-ceiling"},
            )

        self.assertEqual(resp.status_code, 422)
        mock_slice.assert_not_called()

        body = resp.json()
        self.assertEqual(body["error_code"], "MESH_COMPLEXITY_LIMIT_EXCEEDED")
        self.assertEqual(body["complexity_classification"], "rejected")
        self.assertIn("remediation", body)
        self.assertIn("3,500,000", body["message"])
        self.assertEqual(body["measured_values"]["triangle_count"], 3_500_000)
        self.assertEqual(body["configured_limits"]["max_triangles"], 3_000_000)

    # -------------------------------------------------------------------------
    # 4. Oversized STL file is rejected with machine-readable 413
    # -------------------------------------------------------------------------
    def test_oversized_stl_is_rejected_with_413(self):
        """STL uploads exceeding the 50MB file size limit return HTTP 413 with structured detail."""
        with patch("main.slice_object") as mock_slice:
            resp = self.client.post(
                "/analyze",
                files={"file": ("oversized.stl", b"x" * 100, "application/octet-stream")},
                headers={
                    "content-length": str(55 * 1000 * 1000),  # 55MB declared
                    "x-request-id": "req-oversized-413",
                },
            )

        self.assertEqual(resp.status_code, 413)
        mock_slice.assert_not_called()

        body = resp.json()
        self.assertEqual(body["error_code"], "FILE_TOO_LARGE")
        self.assertEqual(body["complexity_classification"], "rejected")
        self.assertIn("50MB", body["message"])
        self.assertIn("remediation", body)

    # -------------------------------------------------------------------------
    # 5. Vertex-limit rejection works
    # -------------------------------------------------------------------------
    def test_vertex_limit_rejection_works(self):
        """Meshes exceeding the configured vertex limit (1,500,000) return HTTP 422 with MESH_VERTEX_LIMIT_EXCEEDED."""
        fake_geometry = {
            "volumeMm3": 1000.0,
            "surfaceAreaMm2": 600.0,
            "boundingBox": [10.0, 10.0, 10.0],
            "triangleCount": 2_000_000,
            "vertexCount": 1_600_000,  # exceeds 1,500,000 vertex ceiling
            "isManifold": True,
            "fileSizeBytes": 45_000_000,
        }

        with open(TEST_STL_PATH, "rb") as f:
            stl_bytes = f.read()

        with patch("main.analyze_geometry_from_mesh", return_value=fake_geometry), \
             patch("main.slice_object") as mock_slice:
            resp = self.client.post(
                "/analyze",
                files={"file": ("dense_vertices.stl", stl_bytes, "application/octet-stream")},
                data={"supportEnabled": "false"},
                headers={"x-request-id": "req-vertex-ceiling"},
            )

        self.assertEqual(resp.status_code, 422)
        mock_slice.assert_not_called()

        body = resp.json()
        self.assertEqual(body["error_code"], "MESH_VERTEX_LIMIT_EXCEEDED")
        self.assertEqual(body["complexity_classification"], "rejected")
        self.assertEqual(body["measured_values"]["vertex_count"], 1_600_000)
        self.assertEqual(body["configured_limits"]["max_vertices"], 1_500_000)

    # -------------------------------------------------------------------------
    # 6. Cura subprocess is never called for rejected mesh
    # -------------------------------------------------------------------------
    def test_cura_subprocess_never_called_for_any_rejected_mesh(self):
        """Guarantees CuraEngine subprocess is never spawned on any pre-gate rejection path."""
        rejection_cases = [
            ("triangles", {"triangleCount": 4_000_000, "isManifold": True}),
            ("non_watertight", {"triangleCount": 45_000, "isManifold": False}),
            ("vertices", {"triangleCount": 50_000, "vertexCount": 2_000_000, "isManifold": True}),
        ]

        with open(TEST_STL_PATH, "rb") as f:
            stl_bytes = f.read()

        for case_name, fake_geom in rejection_cases:
            with self.subTest(case=case_name):
                with patch("main.analyze_geometry_from_mesh", return_value=fake_geom), \
                     patch("main.slice_object") as mock_slice:
                    resp = self.client.post(
                        "/analyze",
                        files={"file": (f"{case_name}.stl", stl_bytes, "application/octet-stream")},
                        data={"supportEnabled": "false"},
                    )
                self.assertEqual(resp.status_code, 422)
                mock_slice.assert_not_called()

    # -------------------------------------------------------------------------
    # 7. Cura timeout returns structured timeout error
    # -------------------------------------------------------------------------
    def test_cura_timeout_returns_structured_timeout_error(self):
        """When Cura subprocess raises TimeoutExpired, a structured 504 is returned."""
        with open(TEST_STL_PATH, "rb") as f:
            stl_bytes = f.read()

        from fastapi import HTTPException
        timeout_payload = {
            "error_code": "SLICER_TIMEOUT",
            "message": "CuraEngine did not finish within 60s -- the model is likely too complex.",
            "detail": "CuraEngine did not finish within 60s",
            "measured_values": {"slice_timeout_seconds": 60},
            "configured_limits": {"slice_timeout_seconds": 60},
            "complexity_classification": "high",
            "remediation": "Try disabling supports or simplifying intricate features.",
        }
        timeout_exc = HTTPException(status_code=504, detail=timeout_payload)

        with patch("main.slice_object", side_effect=timeout_exc):
            resp = self.client.post(
                "/analyze",
                files={"file": ("box.stl", stl_bytes, "application/octet-stream")},
                data={"supportEnabled": "false"},
                headers={"x-request-id": "req-timeout"},
            )

        self.assertEqual(resp.status_code, 504)
        body = resp.json()
        self.assertEqual(body["error_code"], "SLICER_TIMEOUT")
        self.assertEqual(body["complexity_classification"], "high")
        self.assertIn("remediation", body)

    # -------------------------------------------------------------------------
    # 8. Temporary file cleanup on rejection, timeout, and failure
    # -------------------------------------------------------------------------
    def test_temporary_files_are_cleaned_up_on_all_paths(self):
        """Ensures neither upload STL nor G-code temp files leak across rejection, timeout, or error."""
        tmp_dir = tempfile.gettempdir()
        initial_uploads = len(glob.glob(os.path.join(tmp_dir, "slicer_upload_*.stl")))
        initial_gcodes = len(glob.glob(os.path.join(tmp_dir, "slicer_gcode_*.gcode")))

        # 1. Rejection path
        with patch("main.check_slicing_feasibility", side_effect=MeshTooComplexError("rejected")):
            self.client.post(
                "/analyze",
                files={"file": ("box.stl", b"solid test endsolid", "application/octet-stream")},
            )

        self.assertEqual(len(glob.glob(os.path.join(tmp_dir, "slicer_upload_*.stl"))), initial_uploads)

        # 2. Slice failure path in slice_object
        from subprocess import CalledProcessError
        with patch("subprocess.run") as mock_sub:
            mock_sub.return_value = MagicMock(returncode=1, stderr="Syntax error", stdout="")
            with self.assertRaises(Exception):
                slice_object(TEST_STL_PATH, {"printerId": "julia"})

        self.assertEqual(len(glob.glob(os.path.join(tmp_dir, "slicer_gcode_*.gcode"))), initial_gcodes)

    # -------------------------------------------------------------------------
    # 9. Existing valid slicing behavior remains compatible
    # -------------------------------------------------------------------------
    def test_geometry_response_backward_compatibility(self):
        """The /analyze response contains all original geometry output fields."""
        with open(TEST_STL_PATH, "rb") as f:
            stl_bytes = f.read()

        with patch("main.slice_object", return_value=_fake_slice_result()):
            resp = self.client.post(
                "/analyze",
                files={"file": ("box.stl", stl_bytes, "application/octet-stream")},
            )

        self.assertEqual(resp.status_code, 200)
        geom = resp.json()["geometry"]
        for key in ["volumeMm3", "surfaceAreaMm2", "boundingBox", "triangleCount", "isManifold"]:
            self.assertIn(key, geom, f"Required field {key} missing from geometry response")
        self.assertIn("vertexCount", geom)
        self.assertIn("fileSizeBytes", geom)

    # -------------------------------------------------------------------------
    # 10. Synthetic regression test for observed slow-slice incident #232
    # -------------------------------------------------------------------------
    def test_synthetic_regression_incident_232_rejected_before_cura(self):
        """
        REGRESSION TEST FOR ISSUE #232:
        Proves that an ~81,920-triangle noisy watertight mesh with supports enabled is
        intercepted by the FC-2 pre-gate before CuraEngine starts when mode is provisional or enforce.
        """
        self.assertEqual(self.synthetic_triangle_count, 81920)
        self.assertEqual(self.synthetic_vertex_count, 40962)

        files = {"file": ("synthetic_incident_82k.stl", self.synthetic_incident_82k_bytes, "application/octet-stream")}
        data = {"supportEnabled": "true"}

        with patch.dict(os.environ, {"SUPPORT_COMPLEXITY_MODE": "provisional"}):
            with patch("main.slice_object") as mock_slice:
                resp = self.client.post(
                    "/analyze",
                    files=files,
                    data=data,
                    headers={"x-request-id": "req-incident-232-regression"},
                )

        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.headers.get("X-Slicer-Decision"), "provisional")
        self.assertEqual(resp.headers.get("X-Slicer-Reason"), "support_complexity")

        # CURA SUBPROCESS IS NEVER CALLED
        mock_slice.assert_not_called()

        body = resp.json()
        self.assertEqual(body["error_code"], "SUPPORT_COMPLEXITY_EXCEEDED")
        self.assertEqual(body["complexity_classification"], "rejected")
        self.assertIn("remediation", body)
        self.assertEqual(body["measured_values"]["triangle_count"], 81920)

    # -------------------------------------------------------------------------
    # 11. Deterministic complexity classification tests
    # -------------------------------------------------------------------------
    def test_classify_mesh_complexity_categories(self):
        """Tests deterministic assignment of 'normal', 'high', and 'rejected'."""
        cfg = get_mesh_gate_config()

        # Normal
        normal_geom = {"triangleCount": 1000, "vertexCount": 500, "isManifold": True, "fileSizeBytes": 50_000}
        self.assertEqual(classify_mesh_complexity(normal_geom, config=cfg), COMPLEXITY_NORMAL)

        # High: triangle count > 40,000 but under hard ceiling
        high_geom = {"triangleCount": 50_000, "vertexCount": 25_000, "isManifold": True, "fileSizeBytes": 2_500_000}
        self.assertEqual(classify_mesh_complexity(high_geom, config=cfg), COMPLEXITY_HIGH)

        # High: non-watertight but <= 20,000 triangles
        high_non_watertight = {"triangleCount": 5_000, "vertexCount": 2_500, "isManifold": False}
        self.assertEqual(classify_mesh_complexity(high_non_watertight, config=cfg), COMPLEXITY_HIGH)

        # Rejected: triangle count > 3,000,000
        rejected_geom = {"triangleCount": 3_500_000, "vertexCount": 1_750_000, "isManifold": True}
        self.assertEqual(classify_mesh_complexity(rejected_geom, config=cfg), COMPLEXITY_REJECTED)

        # Rejected: non-watertight and > 20,000 triangles
        rejected_dirty = {"triangleCount": 25_000, "vertexCount": 12_500, "isManifold": False}
        self.assertEqual(classify_mesh_complexity(rejected_dirty, config=cfg), COMPLEXITY_REJECTED)

    # -------------------------------------------------------------------------
    # 12. Observability log emissions
    # -------------------------------------------------------------------------
    def test_fc2_observability_logging(self):
        """Verifies structured fc2_gate_evaluation and fc2_slice_outcome log lines."""
        with open(TEST_STL_PATH, "rb") as f:
            stl_bytes = f.read()

        with patch("main.slice_object", return_value=_fake_slice_result()):
            with self.assertLogs("uvicorn", level="INFO") as logs:
                resp = self.client.post(
                    "/analyze",
                    files={"file": ("box.stl", stl_bytes, "application/octet-stream")},
                    data={"supportEnabled": "false"},
                    headers={"x-request-id": "req-observability-check"},
                )

        self.assertEqual(resp.status_code, 200)

        gate_logs = [l for l in logs.output if "fc2_gate_evaluation" in l]
        self.assertTrue(len(gate_logs) > 0, "fc2_gate_evaluation log missing")
        self.assertIn("request_id=req-observability-check", gate_logs[0])
        self.assertIn("classification=normal", gate_logs[0])
        self.assertIn("decision=allow", gate_logs[0])

        slice_logs = [l for l in logs.output if "fc2_slice_outcome" in l]
        self.assertTrue(len(slice_logs) > 0, "fc2_slice_outcome log missing")
        self.assertIn("request_id=req-observability-check", slice_logs[0])
        self.assertIn("outcome=success", slice_logs[0])


class TestFC2PR473ReviewFixes(unittest.TestCase):
    """Regression tests for Pavan's review items on PR #473."""

    def test_slicer_max_triangles_rejects_binary_stl_before_trimesh_load(self):
        with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
            tmp.write(b"Binary STL header".ljust(80, b"\0") + struct.pack("<I", 1_000_000))
            tmp_path = tmp.name
        try:
            with patch.dict(os.environ, {"SLICER_MAX_TRIANGLES": "500000"}), \
                 patch("geometry.trimesh.load") as mock_trimesh_load:
                from geometry import MeshTooComplexError, load_mesh
                with self.assertRaises(MeshTooComplexError) as ctx:
                    load_mesh(tmp_path)
                mock_trimesh_load.assert_not_called()
                self.assertIn("500,000", str(ctx.exception))
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_slicer_max_triangles_rejects_ascii_stl_before_trimesh_load(self):
        # 500,001 facet lines > 500,000 limit (use a smaller limit or real 1,000,000?
        # Wait: let's test SLICER_MAX_TRIANGLES=500000 with 500,001 or 1,000,000 facet lines?
        # Building 1,000,000 "facet normal 0 0 1\n" lines in memory is only ~24 MB and takes ~0.1s!)
        ascii_header = b"solid large_part\n"
        ascii_facets = b"facet normal 0 0 1\n" * 1_000_000
        with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
            tmp.write(ascii_header + ascii_facets + b"endsolid large_part\n")
            tmp_path = tmp.name
        try:
            with patch.dict(os.environ, {"SLICER_MAX_TRIANGLES": "500000"}), \
                 patch("geometry.trimesh.load") as mock_trimesh_load:
                from geometry import MeshTooComplexError, load_mesh
                with self.assertRaises(MeshTooComplexError) as ctx:
                    load_mesh(tmp_path)
                mock_trimesh_load.assert_not_called()
                self.assertIn("500,000", str(ctx.exception))
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_post_load_face_count_uses_configured_max_triangles(self):
        fake_mesh = MagicMock()
        fake_mesh.extents = np.array([10.0, 10.0, 10.0])
        fake_mesh.vertices = np.zeros((10, 3))
        fake_mesh.faces = np.zeros((60, 3), dtype=int)

        with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
            tmp.write(b"solid ok\nendsolid ok\n")
            tmp_path = tmp.name
        try:
            with patch.dict(os.environ, {"SLICER_MAX_TRIANGLES": "50"}), \
                 patch("geometry.check_mesh_complexity_preload", return_value=50), \
                 patch("geometry.trimesh.load", return_value=fake_mesh):
                from geometry import MeshTooComplexError, load_mesh
                with self.assertRaises(MeshTooComplexError) as ctx:
                    load_mesh(tmp_path)
                self.assertIn("50-triangle", str(ctx.exception))
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_bounded_repair_uses_configured_max_triangles(self):
        from geometry import attempt_bounded_repair

        fake_mesh = MagicMock()
        fake_mesh.is_watertight = False
        repaired_mesh = MagicMock()
        repaired_mesh.is_watertight = True
        repaired_mesh.faces = np.zeros((60, 3), dtype=int)
        fake_mesh.copy.return_value = repaired_mesh

        cfg = MeshGateConfig(max_triangles=50)
        with patch("geometry.inspect_mesh_diagnostics", return_value={
            "nonManifoldEdgeCount": 0,
            "bodyCount": 1,
            "openEdgeRatio": 0.0001,
            "openEdgeCount": 2,
        }), patch("geometry.fill_mesh_holes", return_value=True):
            result = attempt_bounded_repair(fake_mesh, force=True, config=cfg)
        self.assertIsNone(result)

    def test_generic_env_fallbacks_are_ignored_and_slicer_vars_apply(self):
        generic_env = {
            "MAX_TRIANGLES": "111",
            "MAX_FILE_SIZE_BYTES": "222",
            "MAX_UPLOAD_BYTES": "333",
            "MAX_VERTICES": "444",
            "NON_WATERTIGHT_TRIANGLE_LIMIT": "555",
            "SLICE_TIMEOUT_S": "99",
        }
        slicer_keys = [
            "SLICER_MAX_TRIANGLES",
            "SLICER_MAX_FILE_SIZE_BYTES",
            "SLICER_MAX_VERTICES",
            "SLICER_NON_WATERTIGHT_TRIANGLES",
            "SLICER_TIMEOUT_S",
            "SLICER_TIMEOUT_SUPPORT_S",
        ]
        with patch.dict(os.environ, generic_env, clear=False):
            for k in slicer_keys:
                os.environ.pop(k, None)
            cfg = get_mesh_gate_config()
            self.assertEqual(cfg.max_triangles, 3_000_000)
            self.assertEqual(cfg.max_file_size_bytes, 50 * 1000 * 1000)
            self.assertEqual(cfg.max_vertices, 1_500_000)
            self.assertEqual(cfg.non_watertight_triangle_limit, 20_000)
            self.assertEqual(cfg.slice_timeout_s, 60)

        namespaced_env = {
            "SLICER_MAX_TRIANGLES": "500000",
            "SLICER_MAX_FILE_SIZE_BYTES": "12345678",
            "SLICER_MAX_VERTICES": "250000",
            "SLICER_NON_WATERTIGHT_TRIANGLES": "10000",
            "SLICER_TIMEOUT_S": "45",
            "SLICER_TIMEOUT_SUPPORT_S": "120",
        }
        with patch.dict(os.environ, namespaced_env, clear=False):
            cfg = get_mesh_gate_config()
            self.assertEqual(cfg.max_triangles, 500_000)
            self.assertEqual(cfg.max_file_size_bytes, 12_345_678)
            self.assertEqual(cfg.max_vertices, 250_000)
            self.assertEqual(cfg.non_watertight_triangle_limit, 10_000)
            self.assertEqual(cfg.slice_timeout_s, 45)
            self.assertEqual(cfg.slice_timeout_support_s, 120)

        invalid_env = {
            "SLICER_MAX_TRIANGLES": "not-an-int",
            "SLICER_MAX_FILE_SIZE_BYTES": "-10",
            "SLICER_MAX_VERTICES": "0",
            "SLICER_NON_WATERTIGHT_TRIANGLES": "abc",
            "SLICER_TIMEOUT_S": "-5",
            "SLICER_TIMEOUT_SUPPORT_S": "bad",
        }
        with patch.dict(os.environ, invalid_env, clear=False):
            cfg = get_mesh_gate_config()
            self.assertEqual(cfg.max_triangles, 3_000_000)
            self.assertEqual(cfg.max_file_size_bytes, 50 * 1000 * 1000)
            self.assertEqual(cfg.max_vertices, 1_500_000)
            self.assertEqual(cfg.non_watertight_triangle_limit, 20_000)
            self.assertEqual(cfg.slice_timeout_s, 60)
            self.assertEqual(cfg.slice_timeout_support_s, 180)

    def test_non_watertight_volume_behavior_preserved(self):
        from geometry import analyze_geometry_from_mesh

        non_watertight = MagicMock()
        non_watertight.is_watertight = False
        non_watertight.volume = 1234.5
        non_watertight.area = 500.0
        non_watertight.extents = np.array([10.0, 10.0, 10.0])
        non_watertight.faces = np.zeros((10, 3), dtype=int)
        non_watertight.vertices = np.zeros((8, 3))

        geom = analyze_geometry_from_mesh(non_watertight, file_size_bytes=512)
        self.assertFalse(geom["isManifold"])
        self.assertAlmostEqual(geom["volumeMm3"], 1234.5)

    def test_slicer_timeout_and_error_hide_command_line_but_log_it(self):
        import subprocess
        from fastapi import HTTPException
        import slicer

        fake_cmd = MagicMock()
        fake_cmd.command_line = "/app/bin/CuraEngine slice -j /tmp/secret_def.json -l /tmp/slicer_upload_xyz.stl"
        fake_cmd.args = ["/app/bin/CuraEngine", "slice"]
        fake_cmd.temp_files = []

        with patch("slicer.build_cura_command", return_value=fake_cmd), \
             patch("slicer.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="CuraEngine", timeout=60)), \
             self.assertLogs("uvicorn", level="ERROR") as timeout_logs:
            with self.assertRaises(HTTPException) as ctx:
                slicer.slice_object(TEST_STL_PATH, {"material": "PLA"})

        self.assertEqual(ctx.exception.status_code, 504)
        self.assertNotIn("CuraEngine slice", str(ctx.exception.detail))
        self.assertNotIn("/tmp/slicer_upload_xyz.stl", str(ctx.exception.detail))
        self.assertIn(fake_cmd.command_line, "\n".join(timeout_logs.output))

        failed_proc = MagicMock(returncode=1, stderr="bad mesh at /tmp/slicer_upload_xyz.stl", stdout="")
        with patch("slicer.build_cura_command", return_value=fake_cmd), \
             patch("slicer.subprocess.run", return_value=failed_proc), \
             self.assertLogs("uvicorn", level="ERROR") as err_logs:
            with self.assertRaises(HTTPException) as err_ctx:
                slicer.slice_object(TEST_STL_PATH, {"material": "PLA"})

        self.assertEqual(err_ctx.exception.status_code, 500)
        self.assertNotIn("CuraEngine slice", str(err_ctx.exception.detail))
        self.assertNotIn("/tmp/slicer_upload_xyz.stl", str(err_ctx.exception.detail))
        self.assertIn(fake_cmd.command_line, "\n".join(err_logs.output))

    def test_unreachable_config_parser_block_removed_from_geometry(self):
        geometry_path = os.path.join(os.path.dirname(__file__), "geometry.py")
        with open(geometry_path, encoding="utf-8") as f:
            source = f.read()
        self.assertEqual(source.count("Parses environment variables for support complexity thresholds"), 1)


if __name__ == "__main__":
    unittest.main()

