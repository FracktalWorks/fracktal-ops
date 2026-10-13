"""Quote lines keep the customer's real file name, not the storage hash.

Before this, the customer UI priced by URL (shared by every upload of the same
bytes), so no name was snapshotted and quotes, orders and the staff views fell
back to the geometry hash ("06c56dc2...ce"). No DB, no network.
"""
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.api.routes.pricing import JobConfig, quote_display_name  # noqa: E402

URL = "https://backend.example/api/files/quote/06c56dc2297d884fe92f48d77f6919d08c11c067f0caf0f85207044beb7454ce.stl"
OTHER_CUSTOMERS_ROW = SimpleNamespace(originalName="someone-elses-bracket.stl")


class QuoteDisplayNameTests(unittest.TestCase):
    def test_the_callers_own_name_wins(self):
        self.assertEqual(quote_display_name("Bracket v2.stl", OTHER_CUSTOMERS_ROW, URL), "Bracket v2.stl")

    def test_a_url_lookup_never_uses_another_customers_name(self):
        self.assertIsNone(quote_display_name(None, OTHER_CUSTOMERS_ROW, URL))

    def test_a_lookup_by_its_own_id_may_use_the_row_name(self):
        self.assertEqual(quote_display_name(None, SimpleNamespace(originalName="gear.stl"), "uuid-of-row"), "gear.stl")

    def test_paths_and_control_characters_are_stripped(self):
        self.assertEqual(quote_display_name("C:\\Users\\me\\parts\\clip.stl", None, URL), "clip.stl")
        self.assertEqual(quote_display_name("../../etc/pass\x00wd.stl", None, URL), "passwd.stl")
        self.assertIsNone(quote_display_name("   ", None, URL))

    def test_the_request_accepts_a_file_name_and_caps_it(self):
        self.assertEqual(JobConfig(fileName="a.stl").fileName, "a.stl")
        with self.assertRaises(Exception):
            JobConfig(fileName="x" * 256)


if __name__ == "__main__":
    unittest.main()
