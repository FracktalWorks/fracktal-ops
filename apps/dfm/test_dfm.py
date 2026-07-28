"""
DFM Checker — Unit Tests
==========================
Synthetic trimesh primitives with known expected verdicts, same style as
apps/dfm/test_dfm.py.
"""

import unittest
import tempfile
import os
import math

import numpy as np
import trimesh

from checks.mesh_integrity import check_mesh_integrity
from checks.overhang import analyze_overhangs
from checks.wall_thickness import check_thin_walls
from checks.cavity import check_cavities, check_cavity_access
from checks.sharp_corners import check_sharp_corners
from checks.support_risk import check_bridge_span, check_trapped_overhang, check_support_risk
from checks.warping import check_warping_risk
from checks.build_volume import check_build_volume
from checks.orientation import auto_orient
from scoring import build_report_summary
from material_thresholds import resolve_thresholds, DEFAULT_MIN_WALL_THICKNESS_MM, DEFAULT_MAX_OVERHANG_ANGLE_DEG
import analysis_cache
from models import MeshIntegrityResult, OverhangResult, ThinWallResult, CavityResult, SupportRiskResult, WarpingRiskResult, SharpCornerResult, TrappedOverhang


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
            self.assertIsNone(result.unit_scale_warning)
        finally:
            os.remove(path)

    def test_oversized_part_gets_unit_scale_warning(self):
        """A 20mm cube mistakenly exported as if 1 unit = 1 meter (so it
        becomes a 20,000mm cube) should trigger the units nudge."""
        mesh = trimesh.creation.box(extents=[20000, 20000, 20000])
        path = _write_stl(mesh)
        try:
            result, _ = check_mesh_integrity(path)
            self.assertIsNotNone(result.unit_scale_warning)
            self.assertIn("large", result.unit_scale_warning.lower())
        finally:
            os.remove(path)

    def test_undersized_part_gets_unit_scale_warning(self):
        """A part under 0.5mm on its largest side is more likely an inches-
        as-mm mistake than a genuinely microscopic real part."""
        mesh = trimesh.creation.box(extents=[0.2, 0.2, 0.2])
        path = _write_stl(mesh)
        try:
            result, _ = check_mesh_integrity(path)
            self.assertIsNotNone(result.unit_scale_warning)
            self.assertIn("small", result.unit_scale_warning.lower())
        finally:
            os.remove(path)

    def test_normal_sized_part_has_no_unit_scale_warning(self):
        mesh = trimesh.creation.box(extents=[50, 30, 20])
        path = _write_stl(mesh)
        try:
            result, _ = check_mesh_integrity(path)
            self.assertIsNone(result.unit_scale_warning)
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
            # A simple missing-face hole has zero non-manifold edges -- proves
            # the M2 distinction doesn't over-flag an ordinary hole.
            self.assertEqual(result.non_manifold_edge_count, 0)
        finally:
            os.remove(path)

    def test_non_manifold_edge_is_distinguished_from_a_hole(self):
        """Proof of the M2 fix: three faces sharing one edge (a classic
        non-manifold 'book' shape) must be reported as a non-manifold edge,
        not mislabeled as an open-boundary hole. Real bug: the message used
        to say 'open boundaries (holes)' regardless of which was actually
        wrong."""
        v0, v1 = [0, 0, 0], [0, 0, 10]
        vA, vB, vC = [10, 0, 5], [-10, 0, 5], [0, 10, 5]
        vertices = np.array([v0, v1, vA, vB, vC])
        faces = np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4]])
        mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
        path = _write_stl(mesh)
        try:
            result, _ = check_mesh_integrity(path)
            self.assertGreaterEqual(result.non_manifold_edge_count, 1)
            self.assertTrue(any("non-manifold" in issue for issue in result.issues))
            # All 3 faces share the one non-manifold edge (v0-v1) -- every
            # one of them must be reported, for solid-highlight rendering.
            self.assertEqual(set(result.non_manifold_face_indices), {0, 1, 2})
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

    def test_degenerate_face_locations_match_known_injection_points_exactly(self):
        """Proof that degenerate_face_locations reflects real per-face
        geometry, not placeholder data: inject zero-area triangles at three
        deliberately distinct, far-apart, arbitrary coordinates and assert
        the engine reports back exactly those coordinates, and only those."""
        box = trimesh.creation.box(extents=[10, 10, 10])
        known_points = [(100.0, 100.0, 100.0), (200.0, 200.0, 200.0), (300.0, 100.0, 300.0)]
        n0 = len(box.vertices)
        extra_verts = []
        extra_faces = []
        for i, p in enumerate(known_points):
            extra_verts.extend([p, p, p])  # zero-area: same point 3x
            base = n0 + i * 3
            extra_faces.append([base, base + 1, base + 2])
        mesh = trimesh.Trimesh(
            vertices=np.vstack([box.vertices, np.array(extra_verts)]),
            faces=np.vstack([box.faces, np.array(extra_faces)]),
            process=False,
        )
        path = _write_stl(mesh)
        try:
            result, _ = check_mesh_integrity(path)
            self.assertEqual(result.degenerate_face_count, 3)
            reported = {tuple(loc) for loc in result.degenerate_face_locations}
            self.assertEqual(reported, set(known_points))
            # degenerate_face_indices must be the exact injected face indices
            # (box.faces has 12 rows, so the 3 appended degenerate faces land
            # at indices 12, 13, 14) -- for solid-highlight rendering, this
            # must point at the REAL triangles, not a placeholder/approximation.
            self.assertEqual(set(result.degenerate_face_indices), {12, 13, 14})
        finally:
            os.remove(path)

    def test_hole_locations_match_known_corners_not_merged_or_fabricated(self):
        """Proof that hole_locations trace real per-hole boundary vertices
        (not one fabricated/averaged centroid per hole): remove two faces at
        opposite (100mm-apart) corners of a large box and assert every single
        reported point is a genuine vertex of one of the two removed
        triangles, that all 6 real vertices (3 per hole) are accounted for,
        and that nothing extra is invented."""
        box = trimesh.creation.box(extents=[100, 100, 100])
        face_centroids = box.triangles_center
        face_a = int(np.argmin(np.linalg.norm(face_centroids - np.array([50, 50, 50]), axis=1)))
        face_b = int(np.argmin(np.linalg.norm(face_centroids - np.array([-50, -50, -50]), axis=1)))
        known_vertices = np.vstack([box.vertices[box.faces[face_a]], box.vertices[box.faces[face_b]]])

        keep = np.ones(len(box.faces), dtype=bool)
        keep[[face_a, face_b]] = False
        holey = trimesh.Trimesh(vertices=box.vertices, faces=box.faces[keep], process=False)
        path = _write_stl(holey)
        try:
            result, _ = check_mesh_integrity(path)
            self.assertEqual(result.hole_count, 2)
            reported = np.array(result.hole_locations)
            # No fabricated points: every reported location must sit on one
            # of the two removed triangles' actual vertices.
            for point in reported:
                dists = np.linalg.norm(known_vertices - point, axis=1)
                self.assertLess(dists.min(), 0.5, f"{point} isn't a real vertex of either removed face")
            # No missing points: all 6 real vertices (3 per hole) must be traced.
            for kv in known_vertices:
                dists = np.linalg.norm(reported - kv, axis=1)
                self.assertLess(dists.min(), 0.5, f"known vertex {kv} was never reported")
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
        # overhang_face_indices is NOT capped at 20 like the centroids above
        # (it's for solid-highlight rendering of the true extent) -- every
        # index must be a real, in-bounds face, and every qualifying face's
        # own normal must genuinely be past the angle limit.
        self.assertGreater(len(result.overhang_face_indices), 20)
        angles = np.degrees(np.arccos(np.clip(mesh.face_normals[:, 2], -1, 1)))
        for idx in result.overhang_face_indices:
            self.assertTrue(0 <= idx < len(mesh.faces))
            self.assertGreater(angles[idx], 135.0)  # 180 - 45deg limit

    def test_tiny_sliver_faces_do_not_count_as_overhang(self):
        """Proof the min-face-area filter works: a box flush on the plate
        (should have ~0% overhang) plus several genuinely tiny (0.001mm^2)
        downward-facing sliver triangles floating well above it. Without the
        filter, these slivers would register as overhang despite being mesh
        noise, not a real overhanging wall."""
        base = trimesh.creation.box(extents=[10, 10, 10])
        base.apply_translation([0, 0, 5])  # flush on the plate, z in [0,10]

        # A few tiny downward-facing triangles floating at z=20 (clearly not
        # touching the plate), each with area ~0.0005mm^2 -- far below any
        # legitimate face size, comparable to a genuine mesh defect.
        slivers = []
        for i in range(5):
            x = i * 2.0
            v0 = [x, 0, 20]
            v1 = [x + 0.03, 0, 20]
            v2 = [x, 0.03, 20]
            slivers.append(trimesh.Trimesh(vertices=[v0, v1, v2], faces=[[0, 2, 1]], process=False))
        combined = trimesh.util.concatenate([base] + slivers)

        result = analyze_overhangs(combined, threshold_angle_deg=45.0)
        self.assertLess(result.overhang_percentage, 1.0)
        self.assertEqual(len(result.overhang_face_centroids), 0)

    def test_borderline_overhang_is_lenient_not_full_weight(self):
        """Proof of the borderline-leniency ramp: a panel at exactly 46deg
        from vertical (1deg past a 45deg limit) must contribute far less than
        its full area to overhang_percentage -- a hard 0/1 cutoff would count
        it identically to a 90deg (fully vertical-facing) overhang."""
        # A small anchor block well below, so the panel above isn't excluded
        # by the on-plate mask (which is relative to the whole mesh's min z).
        anchor = trimesh.creation.box(extents=[2, 2, 2])
        anchor.apply_translation([50, 50, -50])

        # Flat panel initially facing straight down (angle_from_z=180deg),
        # rotated 44deg about X -> angle_from_z=136deg -> exactly 46deg past
        # vertical in conventional DFM terms (verified algebraically: a
        # downward normal rotated 44deg about X lands at angle_from_z=136deg,
        # i.e. 180-45-1=134... rather 90+46=136 -- matches the OH-03 fixture
        # from the DFM proposal's own test catalog: 46deg with a 45deg limit).
        panel = trimesh.Trimesh(
            vertices=[[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]],
            faces=[[0, 2, 1], [0, 3, 2]],  # wound to face -Z (straight down)
            process=False,
        )
        theta = math.radians(44)
        panel.apply_transform(trimesh.transformations.rotation_matrix(theta, [1, 0, 0]))
        panel.apply_translation([0, 0, 30])  # well above the anchor's plate contact

        combined = trimesh.util.concatenate([anchor, panel])
        result = analyze_overhangs(combined, threshold_angle_deg=45.0)

        # A hard cutoff would count the whole ~100mm^2 panel as overhang here
        # (it's the dominant surface area in this mesh); the ramp should cut
        # that down to roughly 1/10th weight (1deg of a 10deg ramp span).
        self.assertLess(result.overhang_surface_area_mm2, 20.0)

    def test_overhang_centroids_cluster_on_the_overhanging_part_only(self):
        """Proof against fake/placeholder highlights: a box flush on the
        plate (should have ~zero overhang) plus a sphere floating well above
        it at a deliberately offset x position. If the check is real, every
        reported centroid must land near the sphere (x in [25,55]) and none
        near the flush box (x in [-10,10])."""
        base = trimesh.creation.box(extents=[10, 10, 10])
        base.apply_translation([0, 0, 5])  # sits on the plate
        sphere = trimesh.creation.icosphere(subdivisions=3, radius=8.0)
        sphere.apply_translation([40, 0, 30])  # floating, offset in x
        combined = trimesh.util.concatenate([base, sphere])
        result = analyze_overhangs(combined, threshold_angle_deg=45.0)
        xs = [c[0] for c in result.overhang_face_centroids]
        self.assertGreater(len(xs), 0)
        self.assertTrue(all(25 <= x <= 55 for x in xs), xs)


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

    def test_borderline_thin_wall_scores_less_severe_than_genuinely_thin(self):
        """Proof of the wall-thickness leniency ramp: a wall marginally under
        the limit (1.95mm vs 2.0mm) must produce a lower thin_wall_percentage
        than an equally-sized wall that's genuinely thin (0.1mm) -- a raw
        count would score both identically since both simply qualify."""
        borderline = trimesh.creation.box(extents=[20, 20, 1.95])
        severe = trimesh.creation.box(extents=[20, 20, 0.1])
        r_borderline = check_thin_walls(borderline, limit_mm=2.0, sample_count=1000)
        r_severe = check_thin_walls(severe, limit_mm=2.0, sample_count=1000)
        self.assertTrue(r_borderline.has_thin_walls)
        self.assertTrue(r_severe.has_thin_walls)
        self.assertLess(r_borderline.thin_wall_percentage, r_severe.thin_wall_percentage)

    def test_thin_regions_cluster_on_the_thin_feature_only(self):
        """Proof against fake/placeholder highlights: a thick (50mm) box
        body plus a genuinely thin (0.3mm) fin offset to x=30. If the check
        is real, every reported thin_region must land near the fin (x in
        [24,36]) and none near the thick body (x in [-25,25])."""
        thick_box = trimesh.creation.box(extents=[50, 50, 50])
        thin_fin = trimesh.creation.box(extents=[10, 10, 0.3])
        thin_fin.apply_translation([30, 0, 0])
        combined = trimesh.util.concatenate([thick_box, thin_fin])
        result = check_thin_walls(combined, limit_mm=2.0, sample_count=2000)
        xs = [r.location[0] for r in result.thin_regions]
        self.assertGreater(len(xs), 0)
        self.assertTrue(all(24 <= x <= 36 for x in xs), xs)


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

    def test_non_watertight_debris_is_not_flagged_as_a_trapped_cavity(self):
        """Proof of a real bug found via manual testing on a genuinely messy
        real-world file: mesh.split() on a badly non-manifold mesh can
        produce hundreds of disconnected, non-watertight shards, several of
        which sit inside a watertight outer shell's bounding box and pass
        the vertex-containment test purely by coincidence. A non-watertight
        component's .volume is documented by trimesh itself as "garbage" --
        treating these as genuine trapped cavities produced 234 false
        "0.0mm3 trapped" results on one real file. Reproduces the shape of
        that bug directly: a non-manifold shard (3 faces sharing one edge,
        splitting into non-watertight fragments) placed fully inside a
        watertight box must NOT be counted."""
        box = trimesh.creation.box(extents=[30, 30, 30])
        v0, v1 = [0, 0, 0], [0, 0, 2]
        vA, vB, vC = [1, 0, 1], [-1, 0, 1], [0, 1, 1]
        shard = trimesh.Trimesh(
            vertices=np.array([v0, v1, vA, vB, vC]),
            faces=np.array([[0, 1, 2], [0, 1, 3], [0, 1, 4]]),
            process=False,
        )
        mesh = trimesh.util.concatenate([box, shard])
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

    def test_narrow_drain_hole_into_large_cavity_is_flagged(self):
        """A single hollow shell (one connected mesh -- never splits into 2
        components, so check_cavities()'s own has_trapped_cavity stays False)
        with one small hole punched in it. The interior is large relative to
        the opening -- this must be flagged by check_cavity_access(), the
        complementary check for a real-but-too-narrow opening."""
        sphere = trimesh.creation.icosphere(subdivisions=3, radius=20.0)
        target = np.array([20, 0, 0])
        dists = np.linalg.norm(sphere.triangles_center - target, axis=1)
        hole_face = np.argmin(dists)
        sphere.faces = np.delete(sphere.faces, hole_face, axis=0)
        sphere.remove_unreferenced_vertices()

        cavities_result = check_cavities(sphere)
        self.assertFalse(cavities_result.has_trapped_cavity)  # single shell, not "sealed"
        self.assertEqual(len(cavities_result.narrow_openings), 1)
        opening = cavities_result.narrow_openings[0]
        self.assertLess(opening.estimated_diameter_mm, 5.0)
        self.assertGreater(opening.estimated_depth_mm / opening.estimated_diameter_mm, 5.0)

    def test_wide_opening_into_shallow_cavity_not_flagged(self):
        """The negative case: a wide opening (diameter comparable to depth)
        must NOT be flagged as a narrow/inaccessible cavity."""
        sphere = trimesh.creation.icosphere(subdivisions=3, radius=20.0)
        target = np.array([20, 0, 0])
        dists = np.linalg.norm(sphere.triangles_center - target, axis=1)
        wide_hole_faces = np.where(dists < 8.0)[0]
        sphere.faces = np.delete(sphere.faces, wide_hole_faces, axis=0)
        sphere.remove_unreferenced_vertices()

        openings, opening_count, _ = check_cavity_access(sphere)
        self.assertEqual(len(openings), 0)
        self.assertEqual(opening_count, 0)


def _l_bracket_mesh(footprint=None, height=10.0):
    """Hand-built L-shaped prism (hexagonal footprint, fan-triangulated caps
    from the one vertex that can see the whole non-convex outline, quad side
    walls split into 2 triangles each). No boolean-mesh library available in
    this environment, so this is built directly from known-good vertices/
    faces -- gives exactly ONE genuine concave internal corner (the inner
    notch of the L) plus several convex outer corners, verified by hand
    against trimesh.face_adjacency_convex before being used as a test fixture."""
    poly = footprint or [(0, 0), (20, 0), (20, 10), (10, 10), (10, 20), (0, 20)]
    bottom = [(x, y, 0.0) for x, y in poly]
    top = [(x, y, height) for x, y in poly]
    vertices = np.array(bottom + top)
    n = len(poly)

    faces = []
    for i in range(1, n - 1):
        faces.append([0, i + 1, i])  # bottom cap, facing -z
    for i in range(1, n - 1):
        faces.append([n, n + i, n + i + 1])  # top cap, facing +z
    for i in range(n):
        j = (i + 1) % n
        b0, b1, t0, t1 = i, j, n + i, n + j
        faces.append([b0, b1, t1])
        faces.append([b0, t1, t0])

    mesh = trimesh.Trimesh(vertices=vertices, faces=np.array(faces), process=False)
    mesh.merge_vertices()
    return mesh


class TestSharpCorners(unittest.TestCase):
    def test_plain_box_has_no_sharp_corners(self):
        """A box's edges are all convex (they bulge outward) -- none should
        be flagged, since sharp CONVEX edges aren't mechanical stress risers."""
        mesh = trimesh.creation.box(extents=[20, 20, 20])
        result = check_sharp_corners(mesh)
        self.assertFalse(result.has_sharp_corners)
        self.assertEqual(result.corner_count, 0)

    def test_l_bracket_detects_the_one_real_concave_corner(self):
        """Proof against fake/placeholder detection: an L-shaped prism has
        exactly one genuine concave internal corner (the inner notch) and
        several convex outer corners. Assert exactly one corner is reported,
        at a 90-degree angle, and its location lands on the known notch line
        (x=10, y=10) -- not fabricated, not one of the convex corners."""
        mesh = _l_bracket_mesh()
        result = check_sharp_corners(mesh)
        self.assertTrue(result.has_sharp_corners)
        self.assertEqual(result.corner_count, 1)
        corner = result.corners[0]
        self.assertAlmostEqual(corner.angle_deg, 90.0, delta=1.0)
        self.assertAlmostEqual(corner.location[0], 10.0, delta=0.5)
        self.assertAlmostEqual(corner.location[1], 10.0, delta=0.5)

    def test_sphere_curvature_is_not_flagged_as_sharp(self):
        """Proof against false positives: a finely-tessellated sphere has
        continuous curvature (small per-edge turn angles from tessellation
        alone), not genuine sharp corners. None of it should cross the
        min_angle_deg threshold."""
        sphere = trimesh.creation.icosphere(subdivisions=3, radius=10)
        result = check_sharp_corners(sphere)
        self.assertFalse(result.has_sharp_corners)

    def test_deeper_notch_scores_more_severely_than_a_shallow_one(self):
        """Proof the severity ramp is real: a 90-degree concave corner (full
        ramp severity) must produce a higher sharp_corner_percentage than a
        shallower concave corner closer to the min_angle_deg floor, on
        comparable meshes."""
        sharp = _l_bracket_mesh()  # 90-degree inner notch
        # A hexagon with a much shallower inward dent (further from 90deg,
        # closer to the ramp floor) via a wider, gentler notch.
        gentle_poly = [(0, 0), (20, 0), (20, 10), (12, 10), (10, 18), (0, 20)]
        gentle = _l_bracket_mesh(footprint=gentle_poly)
        sharp_result = check_sharp_corners(sharp)
        gentle_result = check_sharp_corners(gentle)
        self.assertGreater(sharp_result.sharp_corner_percentage, gentle_result.sharp_corner_percentage)

    def test_corner_count_is_not_silently_capped_at_max_reported(self):
        """Same real bug as support_risk.py's equivalent proof test: the
        `corners` marker list is deliberately capped at 20 for payload size,
        but `corner_count` (used for severity/scoring and the recommendation
        text) must reflect the TRUE total. 25 separate L-brackets, far enough
        apart that none of their corners cluster together, must report
        corner_count=25, not a marker-list-length-capped 20."""
        brackets = [_l_bracket_mesh() for _ in range(25)]
        for i, b in enumerate(brackets):
            b.apply_translation([i * 100, 0, 0])
        mesh = trimesh.util.concatenate(brackets)
        result = check_sharp_corners(mesh)
        self.assertEqual(len(result.corners), 20)  # the marker list IS capped
        self.assertEqual(result.corner_count, 25)  # but the true count is NOT


class TestSupportRisk(unittest.TestCase):
    def test_plain_box_has_no_bridge_or_trapped_overhang(self):
        box = trimesh.creation.box(extents=[20, 20, 20])
        bridges, bridge_count, _ = check_bridge_span(box)
        trapped, trapped_count, _ = check_trapped_overhang(box)
        self.assertEqual(len(bridges), 0)
        self.assertEqual(bridge_count, 0)
        self.assertEqual(len(trapped), 0)
        self.assertEqual(trapped_count, 0)

    def test_wide_bridge_between_two_columns_is_flagged(self):
        """Proof of O3: a slab spanning two columns, with a 40mm gap between
        them, must be reported with a span at least as long as that gap --
        not fabricated, not missed."""
        col_a = trimesh.creation.box(extents=[10, 10, 20]).apply_translation([0, 0, 10])
        col_b = trimesh.creation.box(extents=[10, 10, 20]).apply_translation([50, 0, 10])
        slab = trimesh.creation.box(extents=[60, 10, 2]).apply_translation([25, 0, 21])
        mesh = trimesh.util.concatenate([col_a, col_b, slab])
        bridges, bridge_count, _ = check_bridge_span(mesh, max_bridge_span_mm=30.0)
        self.assertGreaterEqual(len(bridges), 1)
        self.assertEqual(bridge_count, len(bridges))
        self.assertGreaterEqual(bridges[0].span_mm, 40.0)

    def test_short_bridge_under_threshold_not_flagged(self):
        """Negative control: a 5mm gap between columns is well within any
        reasonable bridging limit and must not be flagged."""
        col_a = trimesh.creation.box(extents=[10, 10, 20]).apply_translation([0, 0, 10])
        col_b = trimesh.creation.box(extents=[10, 10, 20]).apply_translation([15, 0, 10])
        slab = trimesh.creation.box(extents=[25, 10, 2]).apply_translation([7.5, 0, 21])
        mesh = trimesh.util.concatenate([col_a, col_b, slab])
        bridges, bridge_count, _ = check_bridge_span(mesh, max_bridge_span_mm=30.0)
        self.assertEqual(len(bridges), 0)
        self.assertEqual(bridge_count, 0)

    def test_shelf_above_another_shelf_is_a_trapped_overhang(self):
        """Proof of O4: a column with two cantilevered shelves, the upper
        directly above the lower. The LOWER shelf's underside overhangs into
        open air all the way to the plate (not trapped). The UPPER shelf's
        underside overhangs directly above the lower shelf -- a support
        column heading straight down from it hits the lower shelf's top
        surface (z=12) before ever reaching the plate (z=0), so it must be
        reported as trapped, blocked at z close to 12, not at the plate."""
        column = trimesh.creation.box(extents=[10, 10, 30]).apply_translation([0, 0, 15])
        lower_shelf = trimesh.creation.box(extents=[30, 10, 2]).apply_translation([10, 0, 11])
        upper_shelf = trimesh.creation.box(extents=[30, 10, 2]).apply_translation([10, 0, 21])
        mesh = trimesh.util.concatenate([column, lower_shelf, upper_shelf])
        trapped, trapped_count, _ = check_trapped_overhang(mesh, overhang_angle_limit_deg=45.0)
        self.assertGreaterEqual(len(trapped), 1)
        self.assertEqual(trapped_count, len(trapped))
        for t in trapped:
            self.assertGreater(t.blocked_at_z_mm, 5.0)  # well above the plate (z=0)
            self.assertLess(t.blocked_at_z_mm, 15.0)  # at the lower shelf, not fabricated higher/lower

    def test_count_is_not_silently_capped_at_max_reported(self):
        """Proof of a real bug found via manual testing (a Stanford Bunny
        report showing suspiciously-round '20' counts for both Trapped
        Overhang and Sharp Corners): the *returned marker list* is
        deliberately capped at max_reported=20 for payload size, but the
        *count* used for severity/scoring and the recommendation text must
        reflect the TRUE total, not the capped list's length -- otherwise a
        mesh with 200 trapped-overhang faces would score identically to one
        with exactly 20. Subdividing the upper shelf's underside into many
        small triangles produces a genuinely-more-than-20-face trapped
        region."""
        column = trimesh.creation.box(extents=[10, 10, 30]).apply_translation([0, 0, 15])
        lower_shelf = trimesh.creation.box(extents=[30, 30, 2]).apply_translation([10, 0, 11])
        upper_shelf = trimesh.creation.box(extents=[30, 30, 2]).apply_translation([10, 0, 21])
        upper_shelf = upper_shelf.subdivide().subdivide()
        mesh = trimesh.util.concatenate([column, lower_shelf, upper_shelf])
        trapped, trapped_count, _ = check_trapped_overhang(mesh, overhang_angle_limit_deg=45.0)
        self.assertEqual(len(trapped), 20)  # the marker list IS capped
        self.assertGreater(trapped_count, 20)  # but the true count is NOT

    def test_small_ring_on_edge_is_not_a_trapped_overhang(self):
        """Proof of a real bug found via a user-reported score: a small ring
        (washer/distance-ring, ~7mm OD) standing on its edge ray-casts from
        the top-inner surface of its hole straight down onto the OPPOSITE
        side of the same hole, just a few mm below -- geometrically
        "blocked" by other solid, but this is exactly how every circular
        hole prints with its axis horizontal (the slicer bridges across the
        shrinking gap near the top, same as any small hole) and isn't a real
        support-strategy problem. Before the min_gap_mm filter, this scored
        as ~88 "trapped" faces on a real user file and tanked the score to
        54/100 despite the part printing fine."""
        ring = trimesh.creation.annulus(r_min=1.5, r_max=3.5, height=2.0, sections=64)
        # Stand the ring on its edge (hole axis horizontal) and rest it on the plate.
        ring.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
        ring.apply_translation([0, 0, -ring.bounds[0][2]])
        _, trapped_count, _ = check_trapped_overhang(ring, overhang_angle_limit_deg=45.0)
        self.assertEqual(trapped_count, 0)


class TestWarpingRisk(unittest.TestCase):
    def test_small_box_has_no_warping_risk(self):
        box = trimesh.creation.box(extents=[10, 10, 10])
        result = check_warping_risk(box, warp_safe_area_mm2=5000.0)
        self.assertFalse(result.has_warping_risk)

    def test_large_flat_base_exceeds_threshold(self):
        """Proof of S3: a 100x100mm flat base (10,000mm^2) must be flagged
        against a 5,000mm^2 threshold, with the exact measured area reported
        (not an approximation)."""
        big_flat = trimesh.creation.box(extents=[100, 100, 5])
        result = check_warping_risk(big_flat, warp_safe_area_mm2=5000.0)
        self.assertTrue(result.has_warping_risk)
        self.assertEqual(result.largest_flat_base_area_mm2, 10000.0)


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

    def test_prefers_wide_flat_orientation_over_tall_narrow_one(self):
        """Proof the width-to-height ratio actually drives ranking: a long
        plank (60x10x10) has ~0% overhang in every axis-aligned resting
        orientation (a box has no angled faces), so the only signal that
        can distinguish "lying flat" from "standing on end" is the tip-over
        risk term. The recommended orientation must be a low, wide one
        (height close to 10mm), not tall-and-narrow (height close to 60mm)."""
        mesh = trimesh.creation.box(extents=[60, 10, 10])
        result = auto_orient(mesh, threshold_angle_deg=45.0)
        self.assertIsNotNone(result.best_orientation.z_height_mm)
        # Standing on its narrow 10x10 end would give z_height ~60mm; lying
        # on a long face gives z_height ~10mm. Assert it picked the latter.
        self.assertLess(result.best_orientation.z_height_mm, 20.0)

    def test_never_recommends_a_corner_balanced_pose(self):
        """Proof of a real bug found via a user-reported case: a part shown
        tipped up and balanced on a single corner, touching the plate at
        almost nothing -- yet Overhang read 0.0% and the auto-orient
        recommendation was exactly that precarious pose. A mostly-vertical
        surface has almost no DOWNWARD-facing area, so face-angle overhang%
        alone can't see that the part can't physically stand like that.
        A 20x20x1 plate tipped 45 deg on two axes is exactly this shape:
        0% overhang (nothing is facing down) but a near-zero base contact
        ratio (only one corner touches). No candidate this unstable may
        ever be the recommendation, regardless of its overhang number."""
        plate = trimesh.creation.box(extents=[20, 20, 1])
        result = auto_orient(plate, threshold_angle_deg=45.0)
        corner_balanced = next(
            c for c in result.candidates
            if c.rotation_x_deg == 45.0 and c.rotation_y_deg == 45.0
        )
        self.assertLess(corner_balanced.base_contact_ratio, 0.02)
        self.assertFalse(corner_balanced.is_recommended)
        for c in result.candidates:
            if c.is_recommended:
                self.assertGreaterEqual(c.base_contact_ratio, 0.02)


class TestScoring(unittest.TestCase):
    def test_clean_box_scores_high(self):
        mesh = trimesh.creation.box(extents=[20, 20, 20])
        mesh_integrity, loaded = check_mesh_integrity(_write_stl(mesh))
        overhang = analyze_overhangs(loaded, 45.0)
        thin_wall = check_thin_walls(loaded, 0.4, 500)
        cavity = check_cavities(loaded)
        support_risk = check_support_risk(loaded)
        warping_risk = check_warping_risk(loaded)
        sharp_corners = check_sharp_corners(loaded)
        score, checks, recommendations = build_report_summary(
            mesh_integrity, overhang, thin_wall, cavity, support_risk, warping_risk, sharp_corners, None, 0.4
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
        support_risk = check_support_risk(loaded)
        warping_risk = check_warping_risk(loaded)
        sharp_corners = check_sharp_corners(loaded)
        score, checks, recommendations = build_report_summary(
            mesh_integrity, overhang, thin_wall, cavity, support_risk, warping_risk, sharp_corners, None, 0.4
        )
        self.assertLessEqual(score, 60)
        self.assertTrue(any(c.verdict == "fail" for c in checks))

    def _clean_supporting_results(self):
        """Minimal, all-passing results for every OTHER check, so a test can
        vary just one check's inputs and see its isolated effect on the score."""
        mesh_integrity = MeshIntegrityResult(
            is_valid_format=True, is_watertight=True, is_manifold=True, has_inverted_normals=False,
            has_volume=True, hole_count=0, degenerate_face_count=0, volume_mm3=1000.0, triangle_count=1000,
        )
        thin_wall = ThinWallResult(
            has_thin_walls=False, min_wall_thickness_mm=2.0, thin_wall_percentage=0.0,
            limit_mm=0.4, sample_count=500, thin_sample_count=0,
        )
        cavity = CavityResult(has_trapped_cavity=False, cavity_count=0, total_trapped_volume_mm3=0.0)
        warping_risk = WarpingRiskResult(has_warping_risk=False, largest_flat_base_area_mm2=0.0, safe_area_threshold_mm2=5000.0)
        sharp_corners = SharpCornerResult(has_sharp_corners=False, sharp_corner_percentage=0.0, corner_count=0)
        return mesh_integrity, thin_wall, cavity, warping_risk, sharp_corners

    def test_trapped_overhang_severity_is_proportional_not_raw_count(self):
        """Proof of a real bug found via a user-reported score: the Stanford
        Bunny (112k triangles) reported 1412 trapped-overhang faces and
        maxed out the entire 30-point Support Risk category on the raw count
        alone -- the same absolute count means something very different on a
        mesh with 2,000 overhanging faces (a lot of genuinely unreachable
        surface) vs one with 200,000 (almost all of it is still fine). Same
        trapped_overhang_count (10) against two different overhang_face_count
        totals must NOT produce the same severity."""
        mesh_integrity, thin_wall, cavity, warping_risk, sharp_corners = self._clean_supporting_results()

        def _score_with(overhang_face_count, trapped_count):
            overhang = OverhangResult(
                overhang_percentage=10.0, total_surface_area_mm2=1000.0, overhang_surface_area_mm2=100.0,
                threshold_angle_deg=45.0, total_face_count=overhang_face_count * 10, overhang_face_count=overhang_face_count,
            )
            trapped = [TrappedOverhang(location=[0, 0, i], blocked_at_z_mm=1.0, gap_mm=5.0) for i in range(trapped_count)]
            support_risk = SupportRiskResult(
                has_bridge_risk=False, has_trapped_overhang=True,
                trapped_overhang_count=trapped_count, trapped_overhangs=trapped,
            )
            score, _, _ = build_report_summary(
                mesh_integrity, overhang, thin_wall, cavity, support_risk, warping_risk, sharp_corners, None, 0.4
            )
            return score

        # Same 10 trapped faces: a small fraction of 2000 overhanging faces
        # (0.5%) should score far better than a small fraction of 20 (50%).
        score_low_ratio = _score_with(overhang_face_count=2000, trapped_count=10)
        score_high_ratio = _score_with(overhang_face_count=20, trapped_count=10)
        self.assertGreater(score_low_ratio, score_high_ratio)
        self.assertGreaterEqual(score_low_ratio, 90)  # 0.5% trapped shouldn't meaningfully hurt
        self.assertLessEqual(score_high_ratio, 75)  # 50% trapped is a real, heavy penalty


class TestMaterialThresholds(unittest.TestCase):
    def test_no_material_no_explicit_uses_global_defaults(self):
        """Byte-for-byte compatibility: a caller who never heard of
        materialKey (every caller before this change) must get identical
        behavior to today."""
        thin, overhang = resolve_thresholds(None, None, None)
        self.assertEqual(thin, DEFAULT_MIN_WALL_THICKNESS_MM)
        self.assertEqual(overhang, DEFAULT_MAX_OVERHANG_ANGLE_DEG)

    def test_material_key_resolves_its_own_thresholds(self):
        thin, overhang = resolve_thresholds("tpu", None, None)
        self.assertEqual(thin, 1.2)
        self.assertEqual(overhang, 30.0)

    def test_explicit_values_win_over_material_key(self):
        thin, overhang = resolve_thresholds("tpu", 3.0, 10.0)
        self.assertEqual(thin, 3.0)
        self.assertEqual(overhang, 10.0)

    def test_unrecognized_material_key_falls_back_to_global_defaults(self):
        thin, overhang = resolve_thresholds("some-future-exotic-resin", None, None)
        self.assertEqual(thin, DEFAULT_MIN_WALL_THICKNESS_MM)
        self.assertEqual(overhang, DEFAULT_MAX_OVERHANG_ANGLE_DEG)

    def test_material_key_is_case_and_whitespace_insensitive(self):
        thin, overhang = resolve_thresholds("  TPU  ", None, None)
        self.assertEqual(thin, 1.2)
        self.assertEqual(overhang, 30.0)


class TestAnalysisCache(unittest.TestCase):
    """Proof of the /analyze speedup: re-analyzing the same uploaded file
    with only a different materialKey must reuse the parsed mesh and every
    material-independent check result (mesh integrity, cavity, sharp
    corners, auto-orient) instead of redoing them -- see analysis_cache.py's
    docstring for why (auto-orient's slicer-service calls are the expensive
    part this is meant to skip)."""

    def setUp(self):
        # Each test gets a clean slate -- these are process-global caches.
        analysis_cache._cache.clear()

    def test_hash_is_deterministic_and_content_sensitive(self):
        self.assertEqual(analysis_cache.hash_file(b"abc"), analysis_cache.hash_file(b"abc"))
        self.assertNotEqual(analysis_cache.hash_file(b"abc"), analysis_cache.hash_file(b"abd"))

    def test_put_then_get_returns_the_same_entry(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        mesh_integrity, _ = check_mesh_integrity(_write_stl(mesh))
        cavity = check_cavities(mesh)
        sharp_corners = check_sharp_corners(mesh)
        analysis_cache.put("key1", mesh, mesh_integrity, cavity, sharp_corners)
        cached = analysis_cache.get("key1")
        self.assertIsNotNone(cached)
        self.assertIs(cached.mesh, mesh)
        self.assertIsNone(cached.auto_orient)  # not requested yet

    def test_unknown_key_is_a_miss(self):
        self.assertIsNone(analysis_cache.get("never-inserted"))

    def test_set_auto_orient_updates_an_existing_entry_lazily(self):
        """A first request without autoOrient must not force a second,
        different-material request for the SAME file to also skip it."""
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        mesh_integrity, _ = check_mesh_integrity(_write_stl(mesh))
        cavity = check_cavities(mesh)
        sharp_corners = check_sharp_corners(mesh)
        analysis_cache.put("key1", mesh, mesh_integrity, cavity, sharp_corners, auto_orient=None)
        result = auto_orient(mesh, 45.0)
        analysis_cache.set_auto_orient("key1", result)
        self.assertIs(analysis_cache.get("key1").auto_orient, result)

    def test_expired_entry_is_evicted_on_read(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        mesh_integrity, _ = check_mesh_integrity(_write_stl(mesh))
        cavity = check_cavities(mesh)
        sharp_corners = check_sharp_corners(mesh)
        analysis_cache.put("key1", mesh, mesh_integrity, cavity, sharp_corners)
        analysis_cache._cache["key1"].inserted_at -= (analysis_cache.CACHE_TTL_SECONDS + 1)
        self.assertIsNone(analysis_cache.get("key1"))
        self.assertNotIn("key1", analysis_cache._cache)

    def test_cache_is_bounded_and_evicts_the_oldest_entry(self):
        mesh = trimesh.creation.box(extents=[10, 10, 10])
        mesh_integrity, _ = check_mesh_integrity(_write_stl(mesh))
        cavity = check_cavities(mesh)
        sharp_corners = check_sharp_corners(mesh)
        for i in range(analysis_cache.MAX_CACHE_ENTRIES):
            analysis_cache.put(f"key{i}", mesh, mesh_integrity, cavity, sharp_corners)
            analysis_cache._cache[f"key{i}"].inserted_at = i  # force a stable insertion order
        self.assertEqual(len(analysis_cache._cache), analysis_cache.MAX_CACHE_ENTRIES)
        analysis_cache.put("one-more", mesh, mesh_integrity, cavity, sharp_corners)
        self.assertEqual(len(analysis_cache._cache), analysis_cache.MAX_CACHE_ENTRIES)
        self.assertNotIn("key0", analysis_cache._cache)  # the oldest was evicted
        self.assertIn("one-more", analysis_cache._cache)


if __name__ == "__main__":
    unittest.main()
