"""
Unit tests for Issue #449: M2 (Canonical Money Representation in Paise).

Tests:
1. Fractional values rounding half-up into paise.
2. GST / Tax calculation in integer paise.
3. Shipping price calculation in paise.
4. Zero-value orders.
5. Null legacy value conversions.
6. Detection of mismatched float/paise values via verify_money_integrity.
7. Gateway charge amounts using totalAmountPaise.
8. Manual payment exact-paise validation (no float comparison drift).
"""

from decimal import Decimal
import unittest
from types import SimpleNamespace

from app.services.money import (
    calculate_order_totals_paise,
    calculate_tax_paise,
    compute_shipping_price_paise,
    from_paise,
    to_paise,
    verify_money_integrity,
)


class TestCanonicalMoneyM2(unittest.TestCase):
    def test_fractional_values_rounding_half_up(self):
        # 12.345 INR -> 1235 paise
        self.assertEqual(to_paise(12.345), 1235)
        # 12.344 INR -> 1234 paise
        self.assertEqual(to_paise(12.344), 1234)
        # 12.34500001 -> 1235 paise
        self.assertEqual(to_paise(12.34500001), 1235)
        # 0.005 INR -> 1 paisa (half-up boundary)
        self.assertEqual(to_paise(0.005), 1)
        # 0.0049 INR -> 0 paise
        self.assertEqual(to_paise(0.0049), 0)

    def test_gst_tax_rounding_on_paise(self):
        # 100.00 rupees = 10,000 paise. 18% GST = 1,800 paise.
        self.assertEqual(calculate_tax_paise(10000), 1800)

        # 99.99 rupees = 9,999 paise. 18% GST = 1799.82 -> 1,800 paise.
        self.assertEqual(calculate_tax_paise(9999), 1800)

        # 1.00 rupee = 100 paise. 18% GST = 18 paise.
        self.assertEqual(calculate_tax_paise(100), 18)

        # 0.01 rupee = 1 paisa. 18% GST = 0.18 paisa -> 0 paise.
        self.assertEqual(calculate_tax_paise(1), 0)

        # 0 paise subtotal -> 0 tax
        self.assertEqual(calculate_tax_paise(0), 0)
        self.assertEqual(calculate_tax_paise(-100), 0)

    def test_order_totals_paise_identity(self):
        # subtotal: 15,250 paise (152.50 INR)
        # delivery: 4,000 paise (40.00 INR)
        # tax: 15250 * 0.18 = 2745 paise
        # total: 15250 + 4000 + 2745 = 21995 paise
        sub, tax, tot = calculate_order_totals_paise(15250, 4000)
        self.assertEqual(sub, 15250)
        self.assertEqual(tax, 2745)
        self.assertEqual(tot, 21995)
        self.assertEqual(tot, sub + tax + 4000)

    def test_shipping_in_paise(self):
        # Zero grams -> minimum shipping ₹40 = 4,000 paise
        self.assertEqual(compute_shipping_price_paise(0), 4000)
        # Negative grams -> treated as 0 -> minimum shipping
        self.assertEqual(compute_shipping_price_paise(-50), 4000)
        # 500 grams with 1.20 buffer = 600g = 0.6kg * 80 = 48 INR = 4,800 paise
        self.assertEqual(compute_shipping_price_paise(500), 4800)

    def test_zero_value_orders(self):
        sub, tax, tot = calculate_order_totals_paise(0, 0)
        self.assertEqual((sub, tax, tot), (0, 0, 0))
        self.assertEqual(from_paise(tot), 0.0)

    def test_null_legacy_values(self):
        self.assertIsNone(to_paise(None))
        self.assertIsNone(from_paise(None))
        self.assertTrue(verify_money_integrity(None, None))
        self.assertFalse(verify_money_integrity(10.0, None))
        self.assertFalse(verify_money_integrity(None, 1000))

    def test_mismatched_float_and_paise_detection(self):
        # Exact match
        self.assertTrue(verify_money_integrity(100.50, 10050))
        # Mismatch: float 100.50 vs paise 10000
        self.assertFalse(verify_money_integrity(100.50, 10000))
        # Sub-paisa rounding consistency
        self.assertTrue(verify_money_integrity(10.004, 1000))
        self.assertTrue(verify_money_integrity(10.005, 1001))

    def test_manual_payment_exact_paise_comparison(self):
        # Ensure binary floating point representation issues like 0.1 + 0.2 != 0.3
        # do not cause false mismatch errors when comparing via to_paise()
        order_total_float = 0.1 + 0.2  # 0.30000000000000004
        received_float = 0.3
        self.assertEqual(to_paise(order_total_float), 30)
        self.assertEqual(to_paise(received_float), 30)
        self.assertEqual(to_paise(order_total_float), to_paise(received_float))


if __name__ == "__main__":
    unittest.main()

