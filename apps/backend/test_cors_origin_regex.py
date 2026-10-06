"""CORS_ALLOWED_ORIGIN_REGEX: per-PR preview sites may call backend-staging,
anything else still may not, and production (variable unset) is unchanged.

main.py reads the CORS settings at import, so each case runs in a fresh
interpreter. No database or network.
"""
import os
import subprocess
import sys
import unittest

PREVIEW_REGEX = r"^https://(staging|pr-[0-9]+)\.fracktal-quotes\.pages\.dev$"

PROBE = r"""
import sys
from fastapi.testclient import TestClient
from main import app
c = TestClient(app)
for origin in sys.argv[1:]:
    r = c.options("/api/materials/", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
    print(origin, r.headers.get("access-control-allow-origin") == origin)
"""

ORIGINS = [
    "https://pr-342.fracktal-quotes.pages.dev",
    "https://staging.fracktal-quotes.pages.dev",
    "https://evil.example.com",
    "https://pr-342.fracktal-quotes.pages.dev.evil.com",
    "https://fracktal-quotes.appliedadditive.com",
]


def allowed(regex):
    env = {**os.environ, "JWT_SECRET_KEY": "test-secret-for-cors-probe-0123456789",
           "CORS_ALLOWED_ORIGINS": "https://fracktal-quotes.appliedadditive.com"}
    env.pop("CORS_ALLOWED_ORIGIN_REGEX", None)
    if regex:
        env["CORS_ALLOWED_ORIGIN_REGEX"] = regex
    out = subprocess.run([sys.executable, "-c", PROBE, *ORIGINS], env=env, capture_output=True,
                         text=True, cwd=os.path.dirname(os.path.abspath(__file__)), timeout=120)
    if out.returncode != 0:
        raise AssertionError(out.stderr[-2000:])
    return {line.rsplit(" ", 1)[0]: line.endswith("True") for line in out.stdout.strip().splitlines()}


class CorsOriginRegexTests(unittest.TestCase):
    def test_staging_regex_admits_previews_only(self):
        got = allowed(PREVIEW_REGEX)
        self.assertTrue(got["https://pr-342.fracktal-quotes.pages.dev"])
        self.assertTrue(got["https://staging.fracktal-quotes.pages.dev"])
        self.assertFalse(got["https://evil.example.com"])
        self.assertFalse(got["https://pr-342.fracktal-quotes.pages.dev.evil.com"])
        self.assertTrue(got["https://fracktal-quotes.appliedadditive.com"])  # exact list still applies

    def test_unset_regex_keeps_the_exact_list_only(self):
        got = allowed(None)
        self.assertFalse(got["https://pr-342.fracktal-quotes.pages.dev"])
        self.assertTrue(got["https://fracktal-quotes.appliedadditive.com"])


if __name__ == "__main__":
    unittest.main()
