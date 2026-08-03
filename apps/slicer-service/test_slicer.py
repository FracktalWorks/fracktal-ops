import os
import unittest
from unittest.mock import patch, MagicMock

import slicer


def _fake_run_factory():
    """Returns a fake subprocess.run that captures the cmd it was called with."""
    captured = {}

    def _fake_run(cmd, capture_output, text):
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
        with patch.object(slicer.subprocess, 'run', side_effect=fake_run), \
             patch.object(slicer.tempfile, 'mkstemp', return_value=(1, '/tmp/fake.gcode')), \
             patch.object(slicer.os, 'close'), \
             patch.object(slicer.os.path, 'exists', return_value=False):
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

    def test_infill_pattern_forced_to_grid(self):
        cmd = self._slice_with_infill(20)
        self.assertEqual(self._setting(cmd, 'infill_pattern'), 'grid')


if __name__ == '__main__':
    unittest.main()
