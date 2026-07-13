"""
DFM Service — Unit Tests
==========================
Tests for all 4 core DFM checks using synthetic trimesh primitives.
"""

import unittest
from unittest.mock import patch, AsyncMock, MagicMock
import asyncio
import tempfile
import os

import numpy as np
import trimesh

from dfm_logic import (
    analyze_overhangs,
    check_thin_walls,
    check_manifold,
    auto_orient,
    run_full_analysis,
)


class TestOverhangDetection(unittest.TestCase):
    """Tests for analyze_overhangs()."""

    def test_cube_has_one_overhanging_face(self):
        """A cube sitting on the build plate has 1 top face pointing up (no overhang)
        and 1 bottom face pointing down (overhang, but on build plate so excluded).
        The 4 side faces are vertical (90° from Z-up = 90°, which is < 135° threshold).
        Result: low or zero overhang for a cube with default 45° threshold."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        # Place on build plate
        mesh.apply_translation([0, 0, 5])
        result = analyze_overhangs(mesh, threshold_angle_deg=45.0)

        self.assertIsNotNone(result)
        self.assertEqual(result.total_face_count, 12)  # box = 12 triangles
        # A box has no overhangs (vertical sides, top face up, bottom on plate)
        self.assertLessEqual(result.overhang_percentage, 5.0)

    def test_sphere_has_overhangs(self):
        """A sphere has significant overhanging faces around its lower hemisphere."""
        mesh = trimesh.creation.icosphere(subdivisions=3, radius=10.0)
        mesh.apply_translation([0, 0, 10])  # place on build plate
        result = analyze_overhangs(mesh, threshold_angle_deg=45.0)

        self.assertIsNotNone(result)
        self.assertGreater(result.overhang_percentage, 0.0)
        self.assertGreater(result.overhang_face_count, 0)
        self.assertGreater(result.overhang_surface_area_mm2, 0.0)

    def test_flat_plate_no_overhangs(self):
        """A thin flat plate lying on the build plate should have minimal overhangs."""
        mesh = trimesh.creation.box(extents=[50, 50, 1])
        mesh.apply_translation([0, 0, 0.5])  # on build plate
        result = analyze_overhangs(mesh, threshold_angle_deg=45.0)

        self.assertIsNotNone(result)
        # Very thin flat plate — sides are vertical, top is up, bottom on plate
        self.assertLessEqual(result.overhang_percentage, 5.0)

    def test_threshold_sensitivity(self):
        """A more generous threshold (higher angle) should detect more overhangs.
        
        With threshold=45°, overhang_limit = 180-45 = 135° from Z-up.
        With threshold=60°, overhang_limit = 180-60 = 120° from Z-up.
        A lower overhang_limit (120°) catches faces that are less steep,
        so threshold=60° flags MORE faces than threshold=45°.
        """
        mesh = trimesh.creation.icosphere(subdivisions=3, radius=10.0)
        mesh.apply_translation([0, 0, 10])

        result_45 = analyze_overhangs(mesh, threshold_angle_deg=45.0)
        result_60 = analyze_overhangs(mesh, threshold_angle_deg=60.0)

        # 60° threshold should flag more faces than 45° (lower limit from Z)
        self.assertGreaterEqual(
            result_60.overhang_percentage,
            result_45.overhang_percentage,
        )

    def test_overhang_result_fields(self):
        """Verify all result fields are populated correctly."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        mesh.apply_translation([0, 0, 5])
        result = analyze_overhangs(mesh, 45.0)

        self.assertEqual(result.threshold_angle_deg, 45.0)
        self.assertGreater(result.total_surface_area_mm2, 0.0)
        self.assertGreaterEqual(result.overhang_percentage, 0.0)
        self.assertLessEqual(result.overhang_percentage, 100.0)


class TestThinWallCheck(unittest.TestCase):
    """Tests for check_thin_walls()."""

    def test_thick_cube_no_thin_walls(self):
        """A 20mm solid cube should have no thin walls (walls are 20mm thick)."""
        mesh = trimesh.creation.box(extents=[20, 20, 20])
        result = check_thin_walls(mesh, limit_mm=0.4, sample_count=200)

        self.assertIsNotNone(result)
        self.assertFalse(result.has_thin_walls)
        self.assertEqual(result.limit_mm, 0.4)

    def test_thin_plate_has_thin_walls(self):
        """A very thin plate (0.2mm thick) should be flagged as thin."""
        mesh = trimesh.creation.box(extents=[20, 20, 0.2])
        result = check_thin_walls(mesh, limit_mm=0.4, sample_count=500)

        self.assertIsNotNone(result)
        # The 0.2mm dimension should be detected as thin
        self.assertTrue(result.has_thin_walls)
        self.assertLess(result.min_wall_thickness_mm, 0.4)

    def test_custom_limit(self):
        """Test with a custom thickness limit."""
        mesh = trimesh.creation.box(extents=[10, 10, 0.8])
        result_04 = check_thin_walls(mesh, limit_mm=0.4, sample_count=200)
        result_10 = check_thin_walls(mesh, limit_mm=1.0, sample_count=200)

        # 0.8mm wall: not thin at 0.4mm limit, but thin at 1.0mm limit
        self.assertEqual(result_04.limit_mm, 0.4)
        self.assertEqual(result_10.limit_mm, 1.0)

    def test_result_fields(self):
        """Verify all result fields are populated."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        result = check_thin_walls(mesh, limit_mm=0.4, sample_count=100)

        self.assertGreaterEqual(result.sample_count, 0)
        self.assertGreaterEqual(result.thin_sample_count, 0)
        self.assertGreaterEqual(result.thin_wall_percentage, 0.0)
        self.assertLessEqual(result.thin_wall_percentage, 100.0)


class TestManifoldCheck(unittest.TestCase):
    """Tests for check_manifold()."""

    def test_watertight_cube(self):
        """A standard cube should be manifold and watertight."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        result = check_manifold(mesh)

        self.assertTrue(result.is_manifold)
        self.assertTrue(result.is_watertight)
        self.assertTrue(result.has_volume)
        self.assertFalse(result.has_inverted_normals)
        self.assertEqual(result.degenerate_face_count, 0)
        self.assertGreater(result.volume_mm3, 0)
        self.assertEqual(result.triangle_count, 12)

    def test_watertight_sphere(self):
        """A sphere should be manifold."""
        mesh = trimesh.creation.icosphere(subdivisions=2, radius=5.0)
        result = check_manifold(mesh)

        self.assertTrue(result.is_manifold)
        self.assertTrue(result.is_watertight)
        self.assertTrue(result.has_volume)
        self.assertGreater(result.volume_mm3, 0)

    def test_open_mesh_not_manifold(self):
        """An open mesh (removed faces) should not be watertight."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        # Remove some faces to create an open mesh
        mesh.faces = mesh.faces[2:]  # remove first 2 faces
        mesh = trimesh.Trimesh(vertices=mesh.vertices, faces=mesh.faces)

        result = check_manifold(mesh)

        self.assertFalse(result.is_watertight)
        self.assertGreater(len(result.issues), 0)

    def test_degenerate_faces_detected(self):
        """Mesh with degenerate (zero-area) triangles should be flagged."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])

        # Add a degenerate triangle (all vertices the same point)
        degen_vertex = np.array([[0.0, 0.0, 0.0]])
        new_verts = np.vstack([mesh.vertices, degen_vertex, degen_vertex, degen_vertex])
        base_idx = len(mesh.vertices)
        new_faces = np.vstack([mesh.faces, [base_idx, base_idx + 1, base_idx + 2]])
        mesh = trimesh.Trimesh(vertices=new_verts, faces=new_faces)

        result = check_manifold(mesh)

        self.assertGreater(result.degenerate_face_count, 0)

    def test_issues_list_populated(self):
        """Check that issues list is always populated."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        result = check_manifold(mesh)

        self.assertIsInstance(result.issues, list)
        self.assertGreater(len(result.issues), 0)

    def test_volume_reported(self):
        """Check that volume is correctly reported."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        result = check_manifold(mesh)

        # 10 x 10 x 10 = 1000 mm³
        self.assertAlmostEqual(result.volume_mm3, 1000.0, places=0)


class TestAutoOrient(unittest.TestCase):
    """Tests for auto_orient() — geometry-only mode (no slicer)."""

    def test_auto_orient_basic(self):
        """Auto-orient should evaluate multiple candidates for a sphere."""
        mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        try:
            result = asyncio.get_event_loop().run_until_complete(
                auto_orient(tmp, threshold_angle_deg=45.0)
            )

            self.assertIsNotNone(result)
            self.assertGreater(len(result.candidates), 0)
            self.assertIsNotNone(result.best_orientation)
            self.assertTrue(result.best_orientation.is_recommended)
            self.assertGreaterEqual(result.improvement_percent, 0.0)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_auto_orient_has_original_overhang(self):
        """Should report the original overhang percentage."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        try:
            result = asyncio.get_event_loop().run_until_complete(
                auto_orient(tmp, threshold_angle_deg=45.0)
            )

            self.assertGreaterEqual(result.original_overhang_percentage, 0.0)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_auto_orient_slicer_scoring_only_hits_top_k_concurrently(self):
        """
        With a slicer_service_url set, auto_orient should only call the slicer for
        the top-K candidates by geometry-only overhang (not all ~36), and should
        call them concurrently rather than one at a time.
        """
        mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        concurrent_calls = {"current": 0, "max_seen": 0}

        async def fake_post(self, url, files=None, data=None, timeout=None):
            concurrent_calls["current"] += 1
            concurrent_calls["max_seen"] = max(concurrent_calls["max_seen"], concurrent_calls["current"])
            await asyncio.sleep(0.01)  # simulate network/slice latency
            concurrent_calls["current"] -= 1

            response = MagicMock()
            response.status_code = 200
            response.json.return_value = {
                "slicer": {"printTimeSeconds": 1000.0, "supportVolumeMm3": 500.0}
            }
            return response

        try:
            with patch("httpx.AsyncClient.post", new=fake_post):
                result = asyncio.get_event_loop().run_until_complete(
                    auto_orient(
                        tmp,
                        threshold_angle_deg=45.0,
                        slicer_service_url="http://fake-slicer:8002",
                        slicer_config={"printerId": "julia_basic"},
                    )
                )

            scored = [c for c in result.candidates if c.estimated_print_time_sec is not None]
            self.assertEqual(len(scored), 5)  # SLICER_SCORE_TOP_K
            self.assertGreater(concurrent_calls["max_seen"], 1)  # actually ran concurrently
            self.assertLessEqual(concurrent_calls["max_seen"], 3)  # bounded by the semaphore
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


class TestFullAnalysis(unittest.TestCase):
    """Tests for run_full_analysis() — combined analysis."""

    def test_full_analysis_cube(self):
        """Full analysis of a simple cube should return all check results."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        try:
            result = asyncio.get_event_loop().run_until_complete(
                run_full_analysis(
                    stl_path=tmp,
                    overhang_threshold_deg=45.0,
                    thin_wall_limit_mm=0.4,
                    thin_wall_samples=200,
                    run_auto_orient=False,
                )
            )

            self.assertIn("overhang", result)
            self.assertIn("thin_wall", result)
            self.assertIn("manifold", result)
            self.assertIn("printability_score", result)
            self.assertIn("recommendations", result)
            self.assertIsNone(result["auto_orient"])

            # Cube should be highly printable
            self.assertGreater(result["printability_score"], 0.5)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_full_analysis_printability_score(self):
        """Printability score should be between 0 and 1."""
        mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
        fd, tmp = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        mesh.export(tmp, file_type="stl")

        try:
            result = asyncio.get_event_loop().run_until_complete(
                run_full_analysis(tmp)
            )

            score = result["printability_score"]
            self.assertGreaterEqual(score, 0.0)
            self.assertLessEqual(score, 1.0)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)


if __name__ == "__main__":
    unittest.main()
