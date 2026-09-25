"""
Mesh grounding for un-rotated uploads (issue #255).

Before the fix, the mesh was only ever moved onto the print bed as a side
effect of a *requested rotation* (`_rotate_stl`). An un-rotated STL whose
lowest point wasn't at Z >= 0 -- a cube centred on the origin is the
textbook case -- was sliced only above Z = 0: CuraEngine exits 0 and returns
plausible numbers for the upper half of the part. Measured against the real
binary on 2026-09-23: a 20 mm cube centred on the origin sliced to 49 layers
(should be ~100) and 195 s / 361 mm^3 instead of 358 s / 603 mm^3.

These are pure/local tests (no CuraEngine binary): the helper is exercised
directly on real trimesh meshes and real STL files, and `slice_object` is
run with CuraEngine mocked so the test can see which file it would hand to
the engine.
"""

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import trimesh

from slicer import _GROUNDING_TOLERANCE_MM, _ground_stl, slice_object


def _box(min_corner, extents=(20.0, 20.0, 20.0)):
    """An axis-aligned box whose bounding-box minimum is `min_corner`."""
    mesh = trimesh.creation.box(extents=extents)
    mesh.apply_translation(np.asarray(min_corner, float) - mesh.bounds[0])
    return mesh


class TestGroundStl(unittest.TestCase):
    def setUp(self):
        self._paths = []

    def tearDown(self):
        for p in self._paths:
            if p and os.path.exists(p):
                os.remove(p)

    def ground(self, mesh):
        path = _ground_stl("unused.stl", mesh=mesh)
        self._paths.append(path)
        return path

    def assertGroundedCopy(self, path, original):
        self.assertIsNotNone(path, "an un-grounded mesh must get a grounded copy")
        grounded = trimesh.load(path)
        np.testing.assert_allclose(grounded.bounds[0], [0, 0, 0], atol=1e-4)
        # Translation only: the part itself must be untouched.
        np.testing.assert_allclose(grounded.extents, original.extents, atol=1e-4)
        self.assertAlmostEqual(abs(grounded.volume), abs(original.volume), places=3)

    def test_centred_on_origin_is_the_reported_bug(self):
        centred = _box((-10, -10, -10))                      # Z in [-10, 10]
        self.assertLess(centred.bounds[0][2], 0)
        self.assertGroundedCopy(self.ground(centred), centred)

    def test_below_the_bed_only_in_z(self):
        below = _box((0, 0, -5))
        self.assertGroundedCopy(self.ground(below), below)

    def test_floating_above_the_bed_is_brought_down(self):
        floating = _box((0, 0, 10))
        self.assertGroundedCopy(self.ground(floating), floating)

    def test_offset_in_xy_only(self):
        # Same convention as the rotated path (origin = bed corner), and it
        # makes a quote independent of where the STL was authored.
        far = _box((100, -40, 0))
        self.assertGroundedCopy(self.ground(far), far)

    def test_already_grounded_mesh_is_left_alone(self):
        on_bed = _box((0, 0, 0))
        self.assertIsNone(_ground_stl("unused.stl", mesh=on_bed))

    def test_tolerance_boundary(self):
        just_inside = _box((0, 0, _GROUNDING_TOLERANCE_MM / 2))
        self.assertIsNone(_ground_stl("unused.stl", mesh=just_inside))
        just_outside = _box((0, 0, _GROUNDING_TOLERANCE_MM * 20))
        self.assertGroundedCopy(self.ground(just_outside), just_outside)

    def test_callers_mesh_is_never_mutated(self):
        centred = _box((-10, -10, -10))
        before = centred.bounds.copy()
        self.ground(centred)
        np.testing.assert_array_equal(centred.bounds, before)

    def test_loads_from_path_when_no_mesh_is_given(self):
        centred = _box((-10, -10, -10))
        fd, src = tempfile.mkstemp(suffix=".stl")
        os.close(fd)
        self._paths.append(src)
        centred.export(src)
        out = _ground_stl(src)
        self._paths.append(out)
        self.assertGroundedCopy(out, centred)

    def test_a_failed_export_leaves_no_temp_file_behind(self):
        before = {f for f in os.listdir(tempfile.gettempdir()) if f.startswith("slicer_grounded_")}
        with patch.object(trimesh.Trimesh, "export", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                _ground_stl("unused.stl", mesh=_box((-10, -10, -10)))
        after = {f for f in os.listdir(tempfile.gettempdir()) if f.startswith("slicer_grounded_")}
        self.assertEqual(after, before, "a failed export must not leak slicer_grounded_* files")

    def test_unreadable_path_does_not_fail_the_request(self):
        # CuraEngine will report its own error for a file it can't read;
        # grounding must not be what turns a request into a failure.
        self.assertIsNone(_ground_stl(os.path.join(tempfile.gettempdir(), "definitely-not-here-255.stl")))

    def test_path_only_load_enforces_the_complexity_ceiling(self):
        # #203: the path-only fallback must go through load_mesh()'s
        # pre-load ceiling, and a too-complex mesh must fail the request
        # rather than be swallowed by the "slice it as uploaded" fallback.
        import struct
        from geometry import MeshTooComplexError

        fd, src = tempfile.mkstemp(suffix=".stl")
        with os.fdopen(fd, "wb") as f:
            f.write(b"oversized".ljust(80, b"\x00") + struct.pack("<I", 3_500_000))
        self._paths.append(src)
        with patch("trimesh.load") as mock_load:
            with self.assertRaises(MeshTooComplexError):
                _ground_stl(src)
            mock_load.assert_not_called()


class TestSliceObjectGrounds(unittest.TestCase):
    """The wiring: which STL does slice_object hand to CuraEngine?"""

    def run_slice(self, mesh, config=None, path="uploaded.stl"):
        seen = {}

        def fake_build(job_config):
            seen["stl_path"] = job_config.stl_path
            seen["existed_during_slice"] = os.path.exists(job_config.stl_path) if job_config.stl_path != path else None
            generated = MagicMock()
            generated.args = ["CuraEngine"]
            generated.command_line = "CuraEngine"
            generated.temp_files = []
            return generated

        completed = MagicMock(returncode=0, stdout="", stderr="")
        with patch("slicer.build_cura_command", side_effect=fake_build), \
             patch("slicer.subprocess.run", return_value=completed):
            result = slice_object(path, {"printerId": "julia_250", **(config or {})}, mesh=mesh)
        if os.path.exists(result["gcodePath"]):
            os.remove(result["gcodePath"])
        return seen

    def test_unrotated_centred_mesh_is_sliced_from_a_grounded_copy(self):
        seen = self.run_slice(_box((-10, -10, -10)))
        self.assertNotEqual(seen["stl_path"], "uploaded.stl")
        self.assertTrue(os.path.basename(seen["stl_path"]).startswith("slicer_grounded_"))
        self.assertTrue(seen["existed_during_slice"])
        # ... and the temp copy is cleaned up afterwards.
        self.assertFalse(os.path.exists(seen["stl_path"]))

    def test_grounded_mesh_is_sliced_as_uploaded(self):
        seen = self.run_slice(_box((0, 0, 0)))
        self.assertEqual(seen["stl_path"], "uploaded.stl")

    def test_rotated_request_still_uses_the_rotate_path(self):
        seen = self.run_slice(_box((0, 0, 0)), config={"rotationXDeg": 90})
        self.assertTrue(os.path.basename(seen["stl_path"]).startswith("slicer_rotated_"))
        self.assertFalse(os.path.exists(seen["stl_path"]))


if __name__ == "__main__":
    unittest.main()
