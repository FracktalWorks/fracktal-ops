"""Support-aware CuraEngine timeout (issue #232 / 2026-09-21 real-binary check)."""

import os
import unittest
from unittest import mock

from slicer import (
    DEFAULT_SLICE_TIMEOUT_S,
    DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S,
    slice_timeout_seconds,
)


class TestSliceTimeout(unittest.TestCase):
    def test_defaults(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SLICE_TIMEOUT_S", None)
            os.environ.pop("SLICE_TIMEOUT_SUPPORT_S", None)
            self.assertEqual(slice_timeout_seconds(False), DEFAULT_SLICE_TIMEOUT_S)
            self.assertEqual(slice_timeout_seconds(True), DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S)

    def test_supports_get_a_larger_budget_than_plain_slices(self):
        # Measured: tree supports ~3x the wall time of normal supports on an
        # 82k-triangle organic mesh (59 s vs 20 s; 12.6 s with no supports).
        self.assertGreaterEqual(DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S, 3 * DEFAULT_SLICE_TIMEOUT_S)
        # ... and stays below the backend's 300 s httpx timeout.
        self.assertLess(DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S, 300)

    def test_env_overrides_and_bad_values_fall_back(self):
        with mock.patch.dict(os.environ, {"SLICE_TIMEOUT_S": "45", "SLICE_TIMEOUT_SUPPORT_S": "120"}):
            self.assertEqual(slice_timeout_seconds(False), 45)
            self.assertEqual(slice_timeout_seconds(True), 120)
        with mock.patch.dict(os.environ, {"SLICE_TIMEOUT_S": "abc", "SLICE_TIMEOUT_SUPPORT_S": "-5"}):
            self.assertEqual(slice_timeout_seconds(False), DEFAULT_SLICE_TIMEOUT_S)
            self.assertEqual(slice_timeout_seconds(True), DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S)


if __name__ == "__main__":
    unittest.main()
