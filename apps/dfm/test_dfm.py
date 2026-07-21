"""
DFM Checker — Unit Tests
==========================
Synthetic trimesh primitives with known expected verdicts, same style as
apps/dfm/test_dfm.py.
"""

import unittest
import tempfile
import os

import numpy as np
import trimesh

from checks.mesh_integrity import check_mesh_integrity
from checks.overhang import analyze_overhangs
from checks.wall_thickness import check_thin_walls
from checks.cavity import check_cavities
from checks.build_volume import check_build_volume
from checks.orientation import auto_orient
from scoring import build_report_summary


def _write_stl(mesh: trimesh.Trimesh) -> str:
    fd, path = tempfile.mkstemp(suffix=".stl")
    os.close(fd)
    mesh.export(path, file_type="stl")
    return path


class TestMeshIntegrity(unittest.TestCase):
    def test_valid_box_is_manifold(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        path = _write_stl(mesh)
        try:
            result, loaded = check_mesh_integrity(path)
            self.assertTrue(result.is_valid_format)
            self.assertTrue(result.is_watertight)
            self.assertTrue(result.is_manifold)
            self.assertIsNotNone(loaded)
        finally:
            os.remove(path)

    def test_garbage_file_fails_format_check(self):
        fd, path = tempfile.mkstemp(suffix=".stl")
        with os.fdopen(fd, "wb") as f:
            f.write(b"this is not a real stl file at all")
        try:
            result, loaded = check_mesh_integrity(path)
            self.assertFalse(result.is_valid_format)
            self.assertIsNone(loaded)
        finally:
            os.remove(path)

    def test_open_mesh_is_not_watertight(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        # Remove one face to create an open boundary
        mesh.faces = mesh.faces[:-1]
        mesh.remove_unreferenced_vertices()
        path = _write_stl(mesh)
        try:
            result, _ = check_mesh_integrity(path)
            self.assertFalse(result.is_watertight)
            self.assertFalse(result.is_manifold)
            self.assertGreaterEqual(len(result.hole_locations), 1)
            self.assertEqual(len(result.hole_locations[0]), 3)
        finally:
            os.remove(path)

    def test_degenerate_faces_are_located(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        # Append a zero-area (degenerate) triangle by duplicating a vertex
        degenerate_face = np.array([[mesh.vertices[0], mesh.vertices[0], mesh.vertices[1]]])
        mesh = trimesh.Trimesh(
            vertices=np.vstack([mesh.vertices, degenerate_face[0]]),
            faces=np.vstack([mesh.faces, [[len(mesh.vertices), len(mesh.vertices) + 1, len(mesh.vertices) + 2]]]),
            process=False,
        )
        path = _write_stl(mesh)
        try:
            result, _ = check_mesh_integrity(path)
            self.assertGreater(result.degenerate_face_count, 0)
            self.assertGreater(len(result.degenerate_face_locations), 0)
            self.assertEqual(len(result.degenerate_face_locations[0]), 3)
        finally:
            os.remove(path)


class TestOverhang(unittest.TestCase):
    def test_box_on_plate_has_low_overhang(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        mesh.apply_translation([0, 0, 5])
        result = analyze_overhangs(mesh, threshold_angle_deg=45.0)
        self.assertLessEqual(result.overhang_percentage, 5.0)

    def test_sphere_has_significant_overhang(self):
        mesh = trimesh.creation.icosphere(subdivisions=3, radius=10.0)
        mesh.apply_translation([0, 0, 10])
        result = analyze_overhangs(mesh, threshold_angle_deg=45.0)
        self.assertGreater(result.overhang_percentage, 0.0)
        self.assertGreater(len(result.overhang_face_centroids), 0)
        self.assertLessEqual(len(result.overhang_face_centroids), 20)
        self.assertEqual(len(result.overhang_face_centroids[0]), 3)


class TestThinWall(unittest.TestCase):
    def test_thick_box_has_no_thin_walls(self):
        mesh = trimesh.creation.box(extents=[20, 20, 20])
        result = check_thin_walls(mesh, limit_mm=0.4, sample_count=500)
        self.assertFalse(result.has_thin_walls)

    def test_thin_box_has_populated_thin_regions(self):
        mesh = trimesh.creation.box(extents=[20, 20, 0.5])
        result = check_thin_walls(mesh, limit_mm=2.0, sample_count=500)
        self.assertTrue(result.has_thin_walls)
        self.assertGreater(len(result.thin_regions), 0)
        self.assertEqual(len(result.thin_regions[0].location), 3)


class TestCavity(unittest.TestCase):
    def test_two_nested_spheres_flagged_as_trapped_cavity(self):
        """An outer sphere with a smaller, fully separate sphere inside it —
        the classic 'hollowed with no drain hole' failure mode. The two
        shells share no geometry, so they're two disconnected components."""
        outer = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
        inner = trimesh.creation.icosphere(subdivisions=2, radius=5.0)
        combined = trimesh.util.concatenate([outer, inner])
        result = check_cavities(combined)
        self.assertTrue(result.has_trapped_cavity)
        self.assertEqual(result.cavity_count, 1)
        self.assertGreater(result.total_trapped_volume_mm3, 0.0)
        self.assertEqual(len(result.cavities), 1)
        self.assertEqual(len(result.cavities[0].centroid), 3)

    def test_single_solid_box_has_no_cavity(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        result = check_cavities(mesh)
        self.assertFalse(result.has_trapped_cavity)
        self.assertEqual(result.cavity_count, 0)

    def test_two_separate_side_by_side_boxes_not_flagged(self):
        """Two disconnected components that do NOT nest (side by side, not
        one inside the other) must not be flagged as a trapped cavity."""
        box_a = trimesh.creation.box(extents=[5, 5, 5])
        box_b = trimesh.creation.box(extents=[5, 5, 5])
        box_b.apply_translation([100, 0, 0])  # far away, no containment
        combined = trimesh.util.concatenate([box_a, box_b])
        result = check_cavities(combined)
        self.assertFalse(result.has_trapped_cavity)


class TestBuildVolume(unittest.TestCase):
    def test_small_part_fits(self):
        mesh = trimesh.creation.box(extents=[50, 50, 50])
        result = check_build_volume(mesh, bed_x_mm=200, bed_y_mm=200, bed_z_mm=200)
        self.assertTrue(result.fits)

    def test_oversized_part_does_not_fit_any_rotation(self):
        mesh = trimesh.creation.box(extents=[500, 500, 500])
        result = check_build_volume(mesh, bed_x_mm=200, bed_y_mm=200, bed_z_mm=200)
        self.assertFalse(result.fits)

    def test_part_fits_only_after_axis_swap(self):
        # 250mm on X exceeds a 200x300x300 bed on X, but fits if X<->Y swap
        mesh = trimesh.creation.box(extents=[250, 100, 100])
        result = check_build_volume(mesh, bed_x_mm=200, bed_y_mm=300, bed_z_mm=300)
        self.assertTrue(result.fits)
        self.assertIsNotNone(result.fitting_rotation_deg)


class TestAutoOrient(unittest.TestCase):
    def test_finds_orientation_at_least_as_good_as_original(self):
        mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
        result = auto_orient(mesh, threshold_angle_deg=45.0)
        self.assertIsNotNone(result.best_orientation)
        self.assertGreaterEqual(result.improvement_percent, 0.0)
        self.assertTrue(result.best_orientation.is_recommended)


class TestScoring(unittest.TestCase):
    def test_clean_box_scores_high(self):
        mesh = trimesh.creation.box(extents=[20, 20, 20])
        mesh_integrity, loaded = check_mesh_integrity(_write_stl(mesh))
        overhang = analyze_overhangs(loaded, 45.0)
        thin_wall = check_thin_walls(loaded, 0.4, 500)
        cavity = check_cavities(loaded)
        score, checks, recommendations = build_report_summary(
            mesh_integrity, overhang, thin_wall, cavity, None, 0.4
        )
        self.assertGreaterEqual(score, 90)
        self.assertTrue(all(c.verdict == "pass" for c in checks))

    def test_non_manifold_mesh_scores_low(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        mesh.faces = mesh.faces[:-1]
        mesh.remove_unreferenced_vertices()
        path = _write_stl(mesh)
        mesh_integrity, loaded = check_mesh_integrity(path)
        os.remove(path)
        overhang = analyze_overhangs(loaded, 45.0)
        thin_wall = check_thin_walls(loaded, 0.4, 500)
        cavity = check_cavities(loaded)
        score, checks, recommendations = build_report_summary(
            mesh_integrity, overhang, thin_wall, cavity, None, 0.4
        )
        self.assertLessEqual(score, 60)
        self.assertTrue(any(c.verdict == "fail" for c in checks))


if __name__ == "__main__":
    unittest.main()
