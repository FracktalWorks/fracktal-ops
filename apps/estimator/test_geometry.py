"""
Geometry primitives: the summary block, the geometry hash, the mesh gate,
and the cross-section/layer-profile machinery everything else is built on.
"""

from __future__ import annotations

import math
import unittest

import numpy as np
import trimesh
from trimesh.creation import box, cylinder

import corpus
import geometry as geo
from sections import (
    compute_layer_profile,
    cross_section_segments,
    fingerprint,
    layer_heights,
    sliding_window_intersections,
    to_multipolygon,
)


class ScaleAndHash(unittest.TestCase):
    def test_unit_conversion(self):
        self.assertEqual(geo.scale_factor({"unit": "mm", "factor": 1.0}), 1.0)
        self.assertEqual(geo.scale_factor({"unit": "cm", "factor": 1.0}), 10.0)
        self.assertEqual(geo.scale_factor({"unit": "m", "factor": 1.0}), 1000.0)
        self.assertAlmostEqual(geo.scale_factor({"unit": "in", "factor": 1.0}), 25.4)
        self.assertAlmostEqual(geo.scale_factor({"unit": "in", "factor": 2.0}), 50.8)

    def test_unknown_unit_raises(self):
        with self.assertRaises(ValueError):
            geo.scale_factor({"unit": "furlong", "factor": 1.0})

    def test_apply_scale_drops_to_z_zero(self):
        m = box(extents=[10, 10, 10])
        m.apply_translation([0, 0, 37.5])
        scaled = geo.apply_scale(m, 2.0)
        self.assertAlmostEqual(float(scaled.bounds[0][2]), 0.0, places=6)
        self.assertAlmostEqual(float(scaled.extents[2]), 20.0, places=6)

    def test_hash_is_orientation_sensitive(self):
        """The estimate is pose-specific, so two poses must not share a hash
        (which rules out trimesh's rotation-invariant identifier)."""
        a = geo.apply_scale(box(extents=[30, 10, 5]), 1.0)
        b = a.copy()
        b.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
        b = geo.apply_scale(b, 1.0)
        self.assertNotEqual(geo.geometry_hash(a), geo.geometry_hash(b))

    def test_hash_is_stable_across_identical_loads(self):
        a = geo.apply_scale(corpus.build("cube_20"), 1.0)
        b = geo.apply_scale(corpus.build("cube_20"), 1.0)
        self.assertEqual(geo.geometry_hash(a), geo.geometry_hash(b))


class Summary(unittest.TestCase):
    def test_cube_summary(self):
        m = geo.apply_scale(box(extents=[60, 40, 20]), 1.0)
        s = geo.geometry_summary(m)
        self.assertAlmostEqual(s["volumeMm3"], 48000.0, delta=1)
        self.assertAlmostEqual(s["surfaceAreaMm2"], 2 * (60 * 40 + 60 * 20 + 40 * 20), delta=1)
        self.assertAlmostEqual(s["boundingBoxVolumeMm3"], 48000.0, delta=1)
        self.assertAlmostEqual(s["packingRatio"], 1.0, places=3)
        self.assertTrue(s["isWatertight"])
        self.assertIsNone(s["unitWarning"])

    def test_packing_ratio_of_a_hollow_part(self):
        m = geo.apply_scale(corpus.build("hollow_box_80x60x40_w2"), 1.0)
        s = geo.geometry_summary(m)
        self.assertLess(s["packingRatio"], 0.20)
        self.assertGreater(s["packingRatio"], 0.10)

    def test_unit_warning_on_a_sub_millimetre_part(self):
        m = geo.apply_scale(box(extents=[20, 20, 20]), 0.001)
        self.assertIsNotNone(geo.geometry_summary(m)["unitWarning"])

    def test_unit_warning_on_an_absurdly_large_part(self):
        m = geo.apply_scale(box(extents=[20, 20, 20]), 1000.0)
        self.assertIsNotNone(geo.geometry_summary(m)["unitWarning"])


class FeasibilityGate(unittest.TestCase):
    def test_watertight_high_triangle_mesh_passes(self):
        geo.check_feasibility({"triangleCount": 327_680, "isManifold": True,
                               "isWatertight": True})

    def test_large_non_watertight_mesh_is_rejected(self):
        with self.assertRaises(geo.MeshTooComplexError):
            geo.check_feasibility({"triangleCount": 43_368, "isWatertight": False})

    def test_small_non_watertight_mesh_is_allowed(self):
        geo.check_feasibility({"triangleCount": 500, "isWatertight": False})

    def test_hard_triangle_ceiling(self):
        with self.assertRaises(geo.MeshTooComplexError):
            geo.check_feasibility({"triangleCount": 4_000_000, "isWatertight": True})

    def test_oversized_binary_stl_is_rejected_before_load(self):
        import os
        import struct
        import tempfile
        from unittest.mock import patch

        raw_count = geo.MAX_TRIANGLE_COUNT + 1
        expected_size = 84 + raw_count * 50

        with tempfile.NamedTemporaryFile(delete=False, suffix=".stl") as f:
            f.write(b"\x00" * 80)
            f.write(struct.pack("<I", raw_count))
            f.flush()
            os.truncate(f.name, expected_size)
            path = f.name

        try:
            with patch("trimesh.load") as mock_load:
                with self.assertRaises(geo.MeshTooComplexError) as ctx:
                    geo.load_mesh(path)
                
                self.assertIn("above the 3,000,000-triangle limit", str(ctx.exception))
                mock_load.assert_not_called()
        finally:
            os.unlink(path)


class LayerHeights(unittest.TestCase):
    def test_cura_mid_layer_planes(self):
        zs = layer_heights(20.0, 0.2, 0.3)
        self.assertEqual(len(zs), 100)
        self.assertAlmostEqual(zs[0], 0.15)
        self.assertAlmostEqual(zs[1], 0.3 + 0.5 * 0.2)

    def test_part_shorter_than_the_first_layer(self):
        self.assertEqual(layer_heights(0.2, 0.2, 0.3), [0.1])

    def test_zero_height(self):
        self.assertEqual(layer_heights(0.0, 0.2, 0.3), [])


class CrossSections(unittest.TestCase):
    def test_box_section_area_is_exact(self):
        m = box(extents=[60, 40, 20])
        m.apply_translation(-m.bounds[0])
        segs = cross_section_segments(m, [10.0])
        self.assertGreater(len(segs[0]), 0)
        lp = compute_layer_profile(m, [10.0])
        self.assertAlmostEqual(lp.polygons[0].area, 2400.0, delta=0.5)

    def test_matches_trimesh_mesh_multiplane_on_a_clean_mesh(self):
        """The vectorised z-bucketed slicer must agree with trimesh's own
        implementation it replaced."""
        m = corpus.build("cylinder_d40_h60")
        zs = [5.0, 20.0, 45.0]
        mine = cross_section_segments(m, zs)
        theirs, _, _ = trimesh.intersections.mesh_multiplane(
            m, plane_origin=[0, 0, 0], plane_normal=[0, 0, 1], heights=zs
        )
        for a, b in zip(mine, theirs):
            self.assertEqual(len(a), len(b))
            # Same segment set, possibly in a different order — compare the
            # total segment length, which is the contour perimeter.
            la = float(np.linalg.norm(a[:, 1] - a[:, 0], axis=1).sum())
            lb = float(np.linalg.norm(b[:, 1] - b[:, 0], axis=1).sum())
            self.assertAlmostEqual(la, lb, places=6)

    def test_hole_subtracts_from_area(self):
        m = corpus.build("tube_d40_d34_h50")
        lp = compute_layer_profile(m, [25.0])
        expected = math.pi * (20.0**2 - 17.0**2)
        self.assertAlmostEqual(lp.polygons[0].area, expected, delta=expected * 0.01)

    def test_section_volume_converges_to_mesh_volume(self):
        """The 100 %-infill self-check's underlying identity (§3.3)."""
        for name in ("cube_20", "cylinder_d40_h60", "hollow_box_80x60x40_w2"):
            m = corpus.build(name)
            zs = layer_heights(float(m.extents[2]), 0.2, 0.3)
            lp = compute_layer_profile(m, zs)
            hs = np.array([0.3 if i == 0 else 0.2 for i in range(len(zs))])
            section_volume = float((lp.areas() * hs).sum())
            self.assertAlmostEqual(
                section_volume / abs(float(m.volume)), 1.0, delta=0.05,
                msg=f"{name}: section volume diverged from mesh volume",
            )

    def test_prismatic_layers_are_byte_identical(self):
        """The identity short-circuits the perf work depends on only fire if
        identical cross-sections really do produce identical WKB."""
        m = corpus.build("cylinder_d40_h60")
        zs = layer_heights(60.0, 0.2, 0.3)
        lp = compute_layer_profile(m, zs)
        distinct = {fingerprint(p) for p in lp.polygons}
        self.assertLessEqual(len(distinct), 5, f"{len(distinct)} distinct layers")

    def test_stitching_stats_are_reported(self):
        m = corpus.build("cube_20")
        lp = compute_layer_profile(m, layer_heights(20.0, 0.2, 0.3))
        stats = lp.stats.as_dict()
        self.assertEqual(stats["openDropped"], 0)
        self.assertEqual(stats["forcedClosed"], 0)

    def test_open_contours_are_stitched_not_dropped(self):
        """trimesh's `polygons_full` silently discards open contours; on the
        bunny that read 32 % of the real volume (research §5.2)."""
        m = corpus.build("cylinder_d40_h60").copy()
        # Punch a hole in the mesh so a layer's contour comes back open.
        keep = np.ones(len(m.faces), dtype=bool)
        keep[[3, 4, 5, 6]] = False
        m.update_faces(keep)
        self.assertFalse(m.is_watertight)
        lp = compute_layer_profile(m, layer_heights(60.0, 0.2, 0.3))
        total = sum(p.area for p in lp.polygons)
        intact = compute_layer_profile(
            corpus.build("cylinder_d40_h60"), layer_heights(60.0, 0.2, 0.3)
        )
        self.assertGreater(total / sum(p.area for p in intact.polygons), 0.95)


class SlidingWindow(unittest.TestCase):
    """The block-decomposed fold that replaced the per-layer neighbour loop."""

    @staticmethod
    def _brute(regions, window, direction):
        n = len(regions)
        out = []
        for i in range(n):
            idx = (
                range(i + 1, i + window + 1) if direction > 0 else range(i - window, i)
            )
            acc = None
            ok = True
            for j in idx:
                if j < 0 or j >= n:
                    ok = False
                    break
                acc = regions[j] if acc is None else to_multipolygon(acc.intersection(regions[j]))
            out.append(acc if ok and acc is not None else to_multipolygon(None))
        return out

    def _regions(self):
        m = corpus.build("l_bracket_overhang")
        zs = layer_heights(50.0, 0.2, 0.3)
        return compute_layer_profile(m, zs).polygons

    def test_matches_a_brute_force_fold_upward(self):
        regions = self._regions()[:40]
        fast = sliding_window_intersections(regions, 8, direction=+1)
        slow = self._brute(regions, 8, +1)
        for i, (a, b) in enumerate(zip(fast, slow)):
            self.assertAlmostEqual(a.area, b.area, delta=1e-6, msg=f"layer {i}")

    def test_matches_a_brute_force_fold_downward(self):
        regions = self._regions()[:40]
        fast = sliding_window_intersections(regions, 6, direction=-1)
        slow = self._brute(regions, 6, -1)
        for i, (a, b) in enumerate(zip(fast, slow)):
            self.assertAlmostEqual(a.area, b.area, delta=1e-6, msg=f"layer {i}")

    def test_out_of_range_windows_are_empty(self):
        regions = self._regions()[:20]
        up = sliding_window_intersections(regions, 8, direction=+1)
        self.assertTrue(up[-1].is_empty)
        dn = sliding_window_intersections(regions, 6, direction=-1)
        self.assertTrue(dn[0].is_empty)

    def test_zero_window_is_all_empty(self):
        regions = self._regions()[:5]
        self.assertTrue(all(r.is_empty for r in sliding_window_intersections(regions, 0, 1)))


class TestMeshDiagnostics(unittest.TestCase):
    def test_watertight_box(self):
        m = box(extents=[10, 10, 10])
        diag = geo.inspect_mesh_diagnostics(m)
        self.assertEqual(diag["triangleCount"], 12)
        self.assertEqual(diag["uniqueEdgeCount"], 18)
        self.assertEqual(diag["openEdgeCount"], 0)
        self.assertEqual(diag["openEdgeRatio"], 0.0)
        self.assertEqual(diag["nonManifoldEdgeCount"], 0)
        self.assertEqual(diag["bodyCount"], 1)
        self.assertTrue(diag["isWatertight"])

    def test_open_mesh_boundary_edges(self):
        m = box(extents=[10, 10, 10])
        m.faces = m.faces[:-1]  # remove 1 triangle
        diag = geo.inspect_mesh_diagnostics(m)
        self.assertEqual(diag["triangleCount"], 11)
        self.assertEqual(diag["openEdgeCount"], 3)
        self.assertGreater(diag["openEdgeRatio"], 0.0)
        self.assertEqual(diag["nonManifoldEdgeCount"], 0)
        self.assertFalse(diag["isWatertight"])

    def test_non_manifold_edges(self):
        verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1]], dtype=float)
        faces = np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4]])
        m = trimesh.Trimesh(vertices=verts, faces=faces)
        diag = geo.inspect_mesh_diagnostics(m)
        self.assertEqual(diag["triangleCount"], 3)
        self.assertEqual(diag["nonManifoldEdgeCount"], 1)
        self.assertEqual(diag["openEdgeCount"], 6)
        self.assertFalse(diag["isWatertight"])

    def test_empty_mesh(self):
        m = trimesh.Trimesh()
        diag = geo.inspect_mesh_diagnostics(m)
        self.assertEqual(diag["triangleCount"], 0)
        self.assertEqual(diag["uniqueEdgeCount"], 0)
        self.assertEqual(diag["openEdgeCount"], 0)
        self.assertEqual(diag["openEdgeRatio"], 0.0)
        self.assertEqual(diag["nonManifoldEdgeCount"], 0)
        self.assertFalse(diag["isWatertight"])

    def test_feasibility_gate_with_mesh_diagnostics(self):
        m = box(extents=[10, 10, 10])
        m.faces = m.faces[:-1]
        # Should not raise for small open mesh, and logs diagnostics safely
        geo.check_feasibility({"triangleCount": 11, "isWatertight": False}, mesh=m)


class TestBoundedRepair(unittest.TestCase):
    def test_flag_enabled_by_default(self):
        self.assertTrue(geo.ENABLE_MESH_BOUNDED_REPAIR)

    def test_watertight_mesh_returns_itself(self):
        m = box(extents=[10, 10, 10])
        repaired = geo.attempt_bounded_repair(m)
        self.assertIs(repaired, m)

    def test_eligible_mesh_repairs_to_watertight(self):
        # 20k-triangle sphere with 1 face removed has ratio < 0.001
        m = trimesh.creation.icosphere(subdivisions=5)
        orig_vol = float(m.volume)
        orig_ext = list(m.extents)
        m.faces = m.faces[:-1]
        self.assertFalse(m.is_watertight)

        repaired = geo.attempt_bounded_repair(m, force=True)
        self.assertIsNotNone(repaired)
        self.assertTrue(repaired.is_watertight)
        # Verify delta invariants
        self.assertLessEqual(
            max(geo.relative_delta(repaired.extents[i], orig_ext[i]) for i in range(3)),
            geo.MAX_BBOX_DELTA_RATIO,
        )
        self.assertLessEqual(
            geo.relative_delta(float(repaired.volume), orig_vol),
            geo.MAX_VOLUME_DELTA_RATIO,
        )

    def test_non_manifold_mesh_rejected(self):
        verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1]], dtype=float)
        faces = np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4]])
        m = trimesh.Trimesh(vertices=verts, faces=faces)
        self.assertIsNone(geo.attempt_bounded_repair(m, force=True))

    def test_excessive_open_edges_rejected(self):
        # Box has 12 faces, removing 1 leaves 3 open edges out of 18 (ratio = 0.166 > 0.001)
        m = box(extents=[10, 10, 10])
        m.faces = m.faces[:-1]
        self.assertIsNone(geo.attempt_bounded_repair(m, force=True))

    def test_multi_component_mesh_rejected(self):
        b1 = box(extents=[10, 10, 10])
        b2 = box(extents=[10, 10, 10])
        b2.apply_translation([30, 0, 0])
        two = trimesh.util.concatenate([b1, b2])
        two.faces = two.faces[:-1]  # make open
        self.assertIsNone(geo.attempt_bounded_repair(two, force=True))


if __name__ == "__main__":
    unittest.main()

