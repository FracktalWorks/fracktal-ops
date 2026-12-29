"""Customer-facing names for order statuses and delivery methods (copy audit 2026-12-24)."""
import unittest
from types import SimpleNamespace

from app.services.status_labels import delivery_method_label, is_pickup, order_status_label


class StatusLabelTests(unittest.TestCase):
    def test_every_status_has_a_plain_name(self):
        for status in ("placed", "confirmed", "model_confirmed", "quote_approved", "pending_payment", "paid",
                       "in_production", "quality_check", "ready", "shipped", "delivered", "cancelled", "refunded"):
            label = order_status_label(status)
            self.assertNotIn("_", label, status)
            self.assertNotEqual(label, status, status)

    def test_enum_members_and_their_string_form_both_work(self):
        self.assertEqual(order_status_label(SimpleNamespace(value="quote_approved")), "Quote accepted")
        self.assertEqual(order_status_label("OrderStatus.quote_approved"), "Quote accepted")

    def test_ready_says_what_it_is_ready_for(self):
        self.assertEqual(order_status_label("ready"), "Ready to ship")
        self.assertEqual(order_status_label("ready", pickup=True), "Ready for pickup")

    def test_delivery_method_never_shows_the_raw_enum(self):
        self.assertEqual(delivery_method_label("standard"), "Courier")
        self.assertEqual(delivery_method_label("pickup"), "Pickup from our workshop")
        self.assertEqual(delivery_method_label(None), "—")
        self.assertTrue(is_pickup(SimpleNamespace(value="pickup")))
        self.assertFalse(is_pickup("standard"))


if __name__ == "__main__":
    unittest.main()
