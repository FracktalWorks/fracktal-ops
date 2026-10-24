"""Identity tokens for calls to the other Cloud Run services (2026-10-24).

With no Google credentials (a laptop, a CI runner) every lookup used to probe
for a metadata server for ~3 s and fail, on every slicer/DFM call, blocking
the event loop. That answer is now remembered there, never on Cloud Run.
"""
import os
import unittest
from unittest.mock import patch

from google.auth.exceptions import DefaultCredentialsError, TransportError

from app.api.core import gcp_auth

AUDIENCE = "https://slicer-service.example.run.app"


class IdentityToken(unittest.TestCase):
    def setUp(self):
        gcp_auth._cached_tokens.clear()
        gcp_auth._token_expiries.clear()
        gcp_auth._no_credentials_here = False
        self.addCleanup(setattr, gcp_auth, "_no_credentials_here", False)
        self.addCleanup(gcp_auth._cached_tokens.clear)
        self.addCleanup(gcp_auth._token_expiries.clear)

    def _lookups(self, error=None, cloud_run=False, calls=2):
        env = {"K_SERVICE": "backend"} if cloud_run else {}
        with patch.dict(os.environ, env, clear=False), \
             patch("google.oauth2.id_token.fetch_id_token",
                   side_effect=error, return_value=None if error else "tok") as fetch:
            if not cloud_run:
                os.environ.pop("K_SERVICE", None)
            results = [gcp_auth.get_cloud_run_identity_token(AUDIENCE) for _ in range(calls)]
        return results, fetch.call_count

    def test_no_credentials_off_cloud_run_is_looked_up_once(self):
        results, lookups = self._lookups(DefaultCredentialsError("none here"))
        self.assertEqual(results, [None, None])
        self.assertEqual(lookups, 1)

    def test_on_cloud_run_a_failed_lookup_is_retried(self):
        results, lookups = self._lookups(DefaultCredentialsError("metadata hiccup"), cloud_run=True)
        self.assertEqual(results, [None, None])
        self.assertEqual(lookups, 2)

    def test_other_errors_are_retried(self):
        _, lookups = self._lookups(TransportError("token endpoint down"))
        self.assertEqual(lookups, 2)

    def test_a_token_is_reused(self):
        results, lookups = self._lookups()
        self.assertEqual(results, ["tok", "tok"])
        self.assertEqual(lookups, 1)


if __name__ == "__main__":
    unittest.main()
