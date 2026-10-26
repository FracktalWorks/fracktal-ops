"""Quote lines the retired Tier 1 estimator priced are still held for a staff
check until they expire (#391); real-slice quote lines never are."""
import json
import unittest

from app.services.provisional_quotes import provisional_review_reason, review_threshold


class ProvisionalGate(unittest.TestCase):
    def test_a_real_slice_is_never_held(self):
        self.assertIsNone(provisional_review_reason({"result": {"total_price": 999999}}, 5000))
        self.assertIsNone(provisional_review_reason(None, 5000))

    def test_value_above_threshold_is_held(self):
        snap = {"provisional": True, "fallback": {"lineValue": 7200.0, "retryable": True}}
        self.assertIn("above the manual-review threshold", provisional_review_reason(snap, 5000))
        self.assertIsNone(provisional_review_reason(snap, 8000))

    def test_non_retryable_and_supported_parts_are_held(self):
        self.assertIn("cannot be re-sliced", provisional_review_reason(
            {"provisional": True, "fallback": {"lineValue": 10, "retryable": False, "reason": "x", "detail": "y"}}, 5000))
        snap = {"provisional": True, "fallback": {"lineValue": 10},
                "estimate": {"request": {"parameters": {"supportEnabled": True}}}}
        self.assertIn("supports", provisional_review_reason(snap, 5000))

    def test_an_error_page_in_the_detail_reads_as_words(self):
        # The slicer's 403 page (12-13 Oct 2026) reached the staff order page as HTML.
        page = ('slicer-service rejected the request (403): <html><head><title>403 Forbidden</title></head>'
                '<body><h1>Error: Forbidden</h1><h2>Your client does not have permission to get URL '
                '<code>/analyze</code> from this server.</h2></body></html>')
        reason = provisional_review_reason(
            {"provisional": True, "fallback": {"lineValue": 10, "retryable": False, "reason": "error", "detail": page}}, 5000)
        self.assertNotIn("<", reason)
        self.assertIn("403 Forbidden", reason)
        self.assertLess(len(reason), 260)

    def test_snapshot_stored_as_json_text(self):
        snap = json.dumps({"provisional": True, "reconciliationFlag": {"summary": "time +40%"}})
        self.assertIn("time +40%", provisional_review_reason(snap, 5000))

    def test_threshold_setting(self):
        self.assertEqual(review_threshold({}), 5000.0)
        self.assertEqual(review_threshold({"settings": {"fallback_manual_review_threshold": 1200}}), 1200.0)


if __name__ == "__main__":
    unittest.main()
