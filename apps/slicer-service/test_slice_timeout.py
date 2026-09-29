"""Support-aware CuraEngine timeout (issue #232 / 2026-09-21 real-binary check)
and its head-room under the hosting platform's request deadline (issue #246
gate 1)."""

import os
import re
import unittest
from unittest import mock

from slicer import (
    DEADLINE_MARGIN_S,
    DEFAULT_REQUEST_DEADLINE_S,
    DEFAULT_SLICE_TIMEOUT_S,
    DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S,
    request_deadline_seconds,
    slice_timeout_seconds,
)

DEPLOY_DOC = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "GCP-CLOUD-RUN-DEPLOY.md")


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


class TestHeadroomUnderTheRequestDeadline(unittest.TestCase):
    """The gate-1 failure: both were 180 s, so Cloud Run killed the request
    before the subprocess timeout could fire. The slice budget has to sit
    strictly under the deadline, with room for the work around it."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("SLICE_TIMEOUT_S", "SLICE_TIMEOUT_SUPPORT_S", "REQUEST_DEADLINE_S"):
            os.environ.pop(name, None)

    def test_defaults_leave_the_margin(self):
        self.assertLessEqual(
            DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S + DEADLINE_MARGIN_S, DEFAULT_REQUEST_DEADLINE_S,
            "the supported-slice budget must leave DEADLINE_MARGIN_S under the request deadline",
        )
        self.assertLess(DEFAULT_SLICE_TIMEOUT_S, DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S)
        self.assertLess(DEFAULT_REQUEST_DEADLINE_S, 300, "must stay below the backend's 300 s httpx timeout")

    def test_the_gate_one_configuration_is_impossible(self):
        # An operator raising the budget to the deadline (the original bug)
        # is capped, not obeyed.
        with mock.patch.dict(os.environ, {"SLICE_TIMEOUT_SUPPORT_S": str(DEFAULT_REQUEST_DEADLINE_S)}):
            self.assertEqual(slice_timeout_seconds(True), DEFAULT_REQUEST_DEADLINE_S - DEADLINE_MARGIN_S)
        with mock.patch.dict(os.environ, {"SLICE_TIMEOUT_S": "9999"}):
            self.assertEqual(slice_timeout_seconds(False), DEFAULT_REQUEST_DEADLINE_S - DEADLINE_MARGIN_S)

    def test_a_shorter_deploy_deadline_tightens_the_cap(self):
        with mock.patch.dict(os.environ, {"REQUEST_DEADLINE_S": "100"}):
            self.assertEqual(request_deadline_seconds(), 100)
            # the 180 s default no longer fits under a 100 s deadline
            self.assertEqual(slice_timeout_seconds(True), 100 - DEADLINE_MARGIN_S)

    def test_bad_deadline_values_fall_back(self):
        for bad in ("abc", "0", "-7"):
            with mock.patch.dict(os.environ, {"REQUEST_DEADLINE_S": bad}):
                self.assertEqual(request_deadline_seconds(), DEFAULT_REQUEST_DEADLINE_S)

    def test_values_under_the_cap_are_untouched(self):
        with mock.patch.dict(os.environ, {"SLICE_TIMEOUT_SUPPORT_S": "120"}):
            self.assertEqual(slice_timeout_seconds(True), 120)


class TestDeadlineMatchesTheDeployRunbook(unittest.TestCase):
    """`DEFAULT_REQUEST_DEADLINE_S` mirrors Cloud Run's `--timeout`, which
    only lives in the deploy runbook. Fail loudly if they drift, because the
    drift is exactly what caused the gate-1 problem."""

    def test_slicer_service_timeout_flag_equals_the_constant(self):
        if not os.path.exists(DEPLOY_DOC):
            self.skipTest("docs/ not available (e.g. running inside the service image)")
        with open(DEPLOY_DOC, encoding="utf-8") as f:
            doc = f.read()
        block = re.search(r"gcloud run deploy slicer-service\b.*?(?:\n\n|\Z)", doc, re.S)
        self.assertIsNotNone(block, "could not find the `gcloud run deploy slicer-service` block in the runbook")
        flag = re.search(r"--timeout=(\d+)s", block.group(0))
        self.assertIsNotNone(flag, "the slicer-service deploy block has no --timeout=<n>s flag")
        self.assertEqual(
            int(flag.group(1)), DEFAULT_REQUEST_DEADLINE_S,
            "docs/GCP-CLOUD-RUN-DEPLOY.md's slicer-service --timeout and slicer.py's "
            "DEFAULT_REQUEST_DEADLINE_S must be changed together",
        )


class TestCuraEngineMemoryLimit(unittest.TestCase):
    """The CuraEngine child's RLIMIT_AS cap (issue #226). It was raised from
    350MB to 3GB on 2026-09-09 after a real customer part aborted with
    std::bad_alloc on Cloud Run, then silently reverted to 2GB by an
    unrelated merge on 2026-09-10 -- nothing pinned it. Pin both ends: high
    enough for the 09-09 incident, and below the container's own memory so
    the cap still fails the child before the container is OOM-killed."""

    def test_limit_is_at_least_the_2026_09_09_value(self):
        from slicer import _CURA_ENGINE_MEMORY_LIMIT_BYTES
        self.assertGreaterEqual(_CURA_ENGINE_MEMORY_LIMIT_BYTES, 3 * 1024 ** 3)

    def test_limit_stays_below_the_documented_container_memory(self):
        from slicer import _CURA_ENGINE_MEMORY_LIMIT_BYTES
        if not os.path.exists(DEPLOY_DOC):
            self.skipTest("deploy doc not present")
        with open(DEPLOY_DOC, encoding="utf-8") as f:
            doc = f.read()
        block = re.search(r"gcloud run deploy slicer-service\b.*?(?:\n\n|\Z)", doc, re.S)
        self.assertIsNotNone(block, "no slicer-service deploy block in the deploy doc")
        flag = re.search(r"--memory=(\d+)Gi", block.group(0))
        self.assertIsNotNone(flag, "the slicer-service deploy block has no --memory=<n>Gi flag")
        self.assertLess(_CURA_ENGINE_MEMORY_LIMIT_BYTES, int(flag.group(1)) * 1024 ** 3)


if __name__ == "__main__":
    unittest.main()
