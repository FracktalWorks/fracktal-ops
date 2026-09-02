"""
Login rate limiter -- memory leak regression test.
====================================================
_login_attempts is a defaultdict(deque): each deque self-trims its own
stale timestamps, but nothing ever removed the outer dict KEY itself, so
every unique (IP, email) pair a login attempt has ever seen accumulated
forever (CLAUDE.md's 2026-08-24 full-stack complexity audit). Fixed with
a periodic sweep piggybacked on the same lock/call path. This test drives
that sweep directly against the module's real state rather than mocking
the db layer, since the leak is in-process bookkeeping, not a DB effect.
"""

import unittest
from unittest.mock import MagicMock, patch

from app.api.routes import auth


def make_request(ip: str) -> MagicMock:
    req = MagicMock()
    req.client.host = ip
    return req


class TestLoginRateLimiterSweep(unittest.TestCase):
    def setUp(self):
        auth._login_attempts.clear()
        auth._last_login_sweep = 0.0

    def tearDown(self):
        auth._login_attempts.clear()
        auth._last_login_sweep = 0.0

    def test_stale_keys_are_swept_after_the_interval(self):
        with patch.object(auth.time, "monotonic", return_value=1000.0):
            auth._check_login_rate_limit(make_request("1.2.3.4"), "a@example.com")
            auth._check_login_rate_limit(make_request("5.6.7.8"), "b@example.com")
        self.assertEqual(len(auth._login_attempts), 2)

        # Far enough past both the rate-limit window and the sweep
        # interval that both earlier keys are stale.
        later = 1000.0 + auth._LOGIN_SWEEP_INTERVAL_SECONDS + auth._LOGIN_WINDOW_SECONDS + 1
        with patch.object(auth.time, "monotonic", return_value=later):
            auth._check_login_rate_limit(make_request("9.9.9.9"), "c@example.com")

        # The sweep must have dropped the two stale keys, leaving only the
        # one just inserted -- not zero (that would mean it dropped
        # everything indiscriminately) and not three (that would mean no
        # sweep happened at all).
        self.assertEqual(len(auth._login_attempts), 1)
        self.assertIn("9.9.9.9:c@example.com", auth._login_attempts)

    def test_rate_limit_still_triggers_across_a_sweep(self):
        # The sweep must not interfere with an in-window key's own attempts
        # still being counted correctly.
        key_ip = "10.0.0.1"
        with patch.object(auth.time, "monotonic", return_value=2000.0):
            for _ in range(auth._LOGIN_MAX_ATTEMPTS):
                auth._check_login_rate_limit(make_request(key_ip), "target@example.com")
            with self.assertRaises(Exception):
                auth._check_login_rate_limit(make_request(key_ip), "target@example.com")


if __name__ == "__main__":
    unittest.main()
