import json
import os
import unittest
from unittest.mock import mock_open, patch, MagicMock

import slicer


def _fake_run_factory():
    """Returns a fake subprocess.run that captures the cmd it was called with."""
    captured = {}

    def _fake_run(cmd, *args, **kwargs):
        captured['cmd'] = cmd
        result = MagicMock()
        result.returncode = 0
        result.stdout = ""
        result.stderr = ""
        return result

    return _fake_run, captured


class TestInfillLineDistance(unittest.TestCase):
    """
    Regression tests for H1 (TEAM-TASKS.md): infill_sparse_density never
    reached the toolpath because CuraEngine's CLI resolves the
    infill_line_distance "value" formula once at JSON-load time and never
    recomputes it from a later -s override of infill_sparse_density.
    Confirmed empirically (2026-08-03): -s infill_sparse_density=0 vs =100
    produced byte-identical G-code against the real CuraEngine binary; -s
    infill_line_distance=<value> directly changed print time/mass. The fix
    computes infill_line_distance in Python and passes it explicitly.
    """

    def _slice_with_infill(self, infill_percent):
        fake_run, captured = _fake_run_factory()
        with patch.object(slicer, '_find_cura_engine_bin', return_value='/app/CuraEngine'), \
             patch.object(slicer.subprocess, 'run', side_effect=fake_run), \
             patch.object(slicer.tempfile, 'mkstemp', return_value=(1, '/tmp/fake.gcode')), \
             patch.object(slicer.os, 'close'), \
             patch.object(slicer.os.path, 'exists', side_effect=lambda p: p == '/app/CuraEngine'):
            slicer.slice_object('/tmp/fake.stl', {
                'printerId': 'julia_basic',
                'layerHeight': 0.2,
                'infillPercent': infill_percent,
            })
        return captured['cmd']

    def _setting(self, cmd, key):
        """Extracts the value passed via `-s key=value` for the given key (last write wins)."""
        value = None
        for i, tok in enumerate(cmd):
            if tok == '-s' and i + 1 < len(cmd) and cmd[i + 1].startswith(f"{key}="):
                value = cmd[i + 1].split('=', 1)[1]
        return value

    def test_infill_sparse_density_still_forwarded(self):
        cmd = self._slice_with_infill(20)
        self.assertEqual(self._setting(cmd, 'infill_sparse_density'), '20.0')

    def test_infill_line_distance_computed_and_forwarded(self):
        cmd = self._slice_with_infill(20)
        # nozzle_size defaults to 0.4 when no printer def file is found (mocked away).
        # distance = (0.4 * 100) / 20 * 2 = 4.0
        self.assertEqual(self._setting(cmd, 'infill_line_distance'), '4.0')

    def test_infill_line_distance_shrinks_as_density_rises(self):
        sparse_cmd = self._slice_with_infill(10)
        dense_cmd = self._slice_with_infill(80)
        sparse_distance = float(self._setting(sparse_cmd, 'infill_line_distance'))
        dense_distance = float(self._setting(dense_cmd, 'infill_line_distance'))
        self.assertGreater(sparse_distance, dense_distance)

    def test_zero_infill_does_not_divide_by_zero(self):
        cmd = self._slice_with_infill(0)
        self.assertEqual(self._setting(cmd, 'infill_line_distance'), '0')

    def test_infill_pattern_defaults_to_grid_when_no_definition_file(self):
        # os.path.exists is mocked to False for every path in this class's
        # helper, so the machine's own .def.json is never actually read —
        # this is the fallback path, not a hardcoded value anymore.
        cmd = self._slice_with_infill(20)
        self.assertEqual(self._setting(cmd, 'infill_pattern'), 'grid')


class TestInfillPatternFromDefinitionFile(unittest.TestCase):
    """
    Regression tests for the pattern-mismatch bug found 2026-08-04:
    slicer.py used to hardcode infill_pattern=grid (multiplier 2 in
    CuraEngine's own infill_line_distance formula) regardless of what
    pattern a given machine's .def.json actually bakes.
    julia_basic.def.json (and the other Julia/Volterra/etc. machines) bake
    'triangles' (multiplier 3), not grid — forcing grid computed a smaller
    infill_line_distance than intended, i.e. denser infill lines,
    overestimating both mass and machine time on every affected machine.
    """

    def _slice_with_fake_definition(self, printer_data: dict, infill_percent=20):
        fake_run, captured = _fake_run_factory()

        def exists_side_effect(path):
            norm = os.path.normpath(path)
            return 'julia_basic.def.json' in norm or norm.endswith('CuraEngine') or path == '/app/CuraEngine'

        with patch.object(slicer, '_find_cura_engine_bin', return_value='/app/CuraEngine'), \
             patch.object(slicer.subprocess, 'run', side_effect=fake_run), \
             patch.object(slicer.tempfile, 'mkstemp', return_value=(1, '/tmp/fake.gcode')), \
             patch.object(slicer.os, 'close'), \
             patch.object(slicer.os.path, 'exists', side_effect=exists_side_effect), \
             patch('builtins.open', mock_open(read_data=json.dumps(printer_data))):
            slicer.slice_object('/tmp/fake.stl', {
                'printerId': 'julia_basic',
                'layerHeight': 0.2,
                'infillPercent': infill_percent,
            })
        return captured['cmd']

    def _setting(self, cmd, key):
        value = None
        for i, tok in enumerate(cmd):
            if tok == '-s' and i + 1 < len(cmd) and cmd[i + 1].startswith(f"{key}="):
                value = cmd[i + 1].split('=', 1)[1]
        return value

    def test_reads_triangles_pattern_from_real_definition_shape(self):
        # Mirrors julia_basic.def.json's actual "overrides" shape exactly.
        printer_data = {"overrides": {"infill_pattern": {"value": "'triangles'", "default_value": "grid"}}}
        cmd = self._slice_with_fake_definition(printer_data)
        self.assertEqual(self._setting(cmd, 'infill_pattern'), 'triangles')

    def test_triangles_multiplier_produces_larger_distance_than_grid(self):
        # Same density, same nozzle size — only the pattern differs.
        triangles_cmd = self._slice_with_fake_definition(
            {"overrides": {"infill_pattern": {"value": "'triangles'"}}}
        )
        grid_cmd = self._slice_with_fake_definition(
            {"overrides": {"infill_pattern": {"value": "'grid'"}}}
        )
        triangles_distance = float(self._setting(triangles_cmd, 'infill_line_distance'))
        grid_distance = float(self._setting(grid_cmd, 'infill_line_distance'))
        # multiplier 3 vs 2 at identical density/nozzle -> triangles distance
        # is exactly 1.5x grid's, i.e. sparser lines, less material than the
        # old always-grid behavior computed for a machine that bakes triangles.
        self.assertAlmostEqual(triangles_distance / grid_distance, 1.5, places=3)

    def test_unknown_pattern_falls_back_to_grid_multiplier(self):
        printer_data = {"overrides": {"infill_pattern": {"value": "'not_a_real_pattern'"}}}
        cmd = self._slice_with_fake_definition(printer_data)
        # infill_pattern itself is still forwarded as whatever was found —
        # only the multiplier used to compute distance falls back to grid's.
        distance = float(self._setting(cmd, 'infill_line_distance'))
        # nozzle 0.4 (no nozzle override in this fake file), density 20,
        # grid multiplier 2 -> (0.4*100)/20*2 = 4.0
        self.assertAlmostEqual(distance, 4.0, places=3)

    def test_missing_overrides_key_does_not_crash(self):
        cmd = self._slice_with_fake_definition({"metadata": {}})
        self.assertEqual(self._setting(cmd, 'infill_pattern'), 'grid')


class TestMeshRotation(unittest.TestCase):
    """
    Regression tests for wiring DFM's accepted auto-orient recommendation
    into the real pricing-determining slice (2026-08-04) — previously the
    part always sliced exactly as uploaded regardless of what DFM scored
    as low-overhang.

    Rotates the mesh's actual vertices via trimesh and slices that rotated
    temp file, rather than passing CuraEngine's mesh_rotation_matrix CLI
    setting — confirmed empirically (direct CuraEngine binary test, real
    20mm cube) that setting is non-functional in this vendored engine
    build despite being the documented mechanism: byte-identical G-code
    with vs. without it, at every scope tried. _rotate_stl() is mocked
    here rather than exercising real trimesh I/O in a unit test — that
    physical-rotation behavior is what the live 45°-about-X test (2559s
    -> 3247s, 2373 -> 2801mm^3 filament) already verified for real.
    """

    def _slice_with_rotation(self, rx=0.0, ry=0.0, rz=0.0):
        fake_run, captured = _fake_run_factory()
        with patch.object(slicer, '_find_cura_engine_bin', return_value='/app/CuraEngine'), \
             patch.object(slicer.subprocess, 'run', side_effect=fake_run), \
             patch.object(slicer, '_rotate_stl', return_value='/tmp/rotated.stl') as mock_rotate, \
             patch.object(slicer.tempfile, 'mkstemp', return_value=(1, '/tmp/fake.gcode')), \
             patch.object(slicer.os, 'close'), \
             patch.object(slicer.os.path, 'exists', return_value=True), \
             patch.object(slicer.os, 'remove'):
            slicer.slice_object('/tmp/fake.stl', {
                'printerId': 'julia_basic',
                'layerHeight': 0.2,
                'infillPercent': 20,
                'rotationXDeg': rx,
                'rotationYDeg': ry,
                'rotationZDeg': rz,
            })
        return captured['cmd'], mock_rotate

    def test_zero_rotation_never_calls_rotate_stl(self):
        # Default (no rotation given at all) must stay byte-identical to
        # every caller that predates this feature — including never
        # touching the filesystem to write a rotated copy.
        cmd, mock_rotate = self._slice_with_rotation()
        mock_rotate.assert_not_called()
        self.assertIn('/tmp/fake.stl', cmd)

    def test_nonzero_rotation_calls_rotate_stl_with_the_given_angles(self):
        cmd, mock_rotate = self._slice_with_rotation(rx=10, ry=20, rz=90)
        mock_rotate.assert_called_once_with('/tmp/fake.stl', 10, 20, 90)

    def test_rotated_path_is_used_for_slicing_not_the_original(self):
        cmd, mock_rotate = self._slice_with_rotation(rz=90)
        self.assertIn('/tmp/rotated.stl', cmd)
        self.assertNotIn('/tmp/fake.stl', cmd)

    def test_90_degrees_about_z_matches_hand_computed_matrix(self):
        # Rz(90deg) alone: [[0,-1,0],[1,0,0],[0,0,1]] (cos90=0, sin90=1).
        matrix = slicer._rotation_matrix_3x3(0, 0, 90)
        expected = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]
        for row, expected_row in zip(matrix, expected):
            for val, expected_val in zip(row, expected_row):
                self.assertAlmostEqual(val, expected_val, places=6)

    def test_zero_rotation_is_identity_matrix(self):
        matrix = slicer._rotation_matrix_3x3(0, 0, 0)
        for row, expected_row in zip(matrix, [[1, 0, 0], [0, 1, 0], [0, 0, 1]]):
            for val, expected_val in zip(row, expected_row):
                self.assertAlmostEqual(val, expected_val, places=6)


class TestExplicitNozzleSizeOverride(unittest.TestCase):
    """
    Regression tests for wiring the real Machine.nozzleSizeMm DB field into
    the slice (2026-08-04) — previously nozzle size ONLY ever came from
    regex-parsing a hardcoded preferred_variant_name string inside the
    machine's own .def.json; editing the dashboard field did nothing.
    """

    def _slice_with_nozzle(self, nozzle_size_mm=None):
        fake_run, captured = _fake_run_factory()
        config = {
            'printerId': 'julia_basic',
            'layerHeight': 0.2,
            'infillPercent': 20,
        }
        if nozzle_size_mm is not None:
            config['nozzleSizeMm'] = nozzle_size_mm
        with patch.object(slicer, '_find_cura_engine_bin', return_value='/app/CuraEngine'), \
             patch.object(slicer.subprocess, 'run', side_effect=fake_run), \
             patch.object(slicer.tempfile, 'mkstemp', return_value=(1, '/tmp/fake.gcode')), \
             patch.object(slicer.os, 'close'), \
             patch.object(slicer.os.path, 'exists', side_effect=lambda p: p == '/app/CuraEngine'):
            slicer.slice_object('/tmp/fake.stl', config)
        return captured['cmd']

    def _setting(self, cmd, key):
        value = None
        for i, tok in enumerate(cmd):
            if tok == '-s' and i + 1 < len(cmd) and cmd[i + 1].startswith(f"{key}="):
                value = cmd[i + 1].split('=', 1)[1]
        return value

    def test_no_override_emits_no_explicit_nozzle_flag(self):
        # No printer .def.json found (mocked away) and no explicit
        # override -> no -s machine_nozzle_size flag at all (0.4 is only
        # the internal Python default used for infill_line_distance below,
        # never emitted as its own CLI flag unless something set it).
        cmd = self._slice_with_nozzle()
        self.assertIsNone(self._setting(cmd, 'machine_nozzle_size'))

    def test_explicit_override_wins(self):
        cmd = self._slice_with_nozzle(nozzle_size_mm=0.6)
        self.assertEqual(self._setting(cmd, 'machine_nozzle_size'), '0.6')

    def test_explicit_override_also_updates_line_width(self):
        # line_width must track the real nozzle size too, same as the
        # static-file-parsed path already does.
        cmd = self._slice_with_nozzle(nozzle_size_mm=0.6)
        self.assertEqual(self._setting(cmd, 'line_width'), '0.6')

    def test_explicit_override_also_updates_infill_line_distance(self):
        # infill_line_distance is derived from nozzle_size — the override
        # must actually flow through to it, not just to machine_nozzle_size.
        default_cmd = self._slice_with_nozzle()
        override_cmd = self._slice_with_nozzle(nozzle_size_mm=0.8)
        default_distance = float(self._setting(default_cmd, 'infill_line_distance'))
        override_distance = float(self._setting(override_cmd, 'infill_line_distance'))
        # distance scales linearly with nozzle size at fixed density/pattern
        self.assertAlmostEqual(override_distance / default_distance, 0.8 / 0.4, places=3)


if __name__ == '__main__':
    unittest.main()
