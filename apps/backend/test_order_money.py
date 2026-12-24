"""services/order_money.py (#596 step 1, phase A).

These tests pin TODAY's order-money outputs, float rounding included. When
#596 switches the module to half-up paise in one change, the golden vectors
and the known-gap test below change with it, on purpose.
"""
import unittest

from app.services.money import DEFAULT_GST_RATE, to_paise
from app.services.order_money import OrderMoney, compute_order_money
from app.services.quote_totals import compute_quote_group_snapshot


def _old_inline(subtotal, delivery):
    """Reference: the inline expressions services/orders.py used before this
    module (new-order and merge-into-open-order sites, identical), copied
    verbatim apart from the variable names."""
    tax_amount = round(subtotal * DEFAULT_GST_RATE, 2)
    total_amount = round(subtotal + tax_amount + delivery, 2)
    return (
        subtotal, tax_amount, delivery, total_amount,
        to_paise(subtotal), to_paise(tax_amount), to_paise(delivery), to_paise(total_amount),
    )


def _as_tuple(m: OrderMoney):
    return (
        m.subtotal, m.tax, m.delivery, m.total,
        m.subtotal_paise, m.tax_paise, m.delivery_paise, m.total_paise,
    )


# Golden vectors: generated on main at 3a7c3c2eb by running the OLD inline
# expressions in services/orders.py (round(subtotal * DEFAULT_GST_RATE, 2),
# round(subtotal + tax + delivery, 2), money.to_paise on each value) over
# these inputs and copying the printed results here.
# (subtotal, delivery) -> (subtotal, tax, delivery, total, *paise)
GOLDEN = [
    ((1000.25, 40.0), (1000.25, 180.04, 40.0, 1220.29, 100025, 18004, 4000, 122029)),
    ((1000.25, 0.0), (1000.25, 180.04, 0.0, 1180.29, 100025, 18004, 0, 118029)),
    ((1003.25, 40.0), (1003.25, 180.58, 40.0, 1223.83, 100325, 18058, 4000, 122383)),
    ((1003.25, 0.0), (1003.25, 180.58, 0.0, 1183.83, 100325, 18058, 0, 118383)),
    ((0.25, 40.0), (0.25, 0.04, 40.0, 40.29, 25, 4, 4000, 4029)),
    ((0.25, 0.0), (0.25, 0.04, 0.0, 0.29, 25, 4, 0, 29)),
    ((0.0, 40.0), (0.0, 0.0, 40.0, 40.0, 0, 0, 4000, 4000)),
    ((0.0, 0.0), (0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0)),
    # Two lines summed as orders.py sums them (subtotal += line_total), left
    # unrounded as the new-order path stores it unless price_as_quoted.
    ((100.1 + 200.2, 40.0), (300.29999999999995, 54.05, 40.0, 394.35, 30030, 5405, 4000, 39435)),
    ((100.1 + 200.2, 0.0), (300.29999999999995, 54.05, 0.0, 354.35, 30030, 5405, 0, 35435)),
    ((1234.5 + 678.9, 40.0), (1913.4, 344.41, 40.0, 2297.81, 191340, 34441, 4000, 229781)),
]


class GoldenVectorTests(unittest.TestCase):
    def test_golden_vectors(self):
        for (subtotal, delivery), expected in GOLDEN:
            with self.subTest(subtotal=subtotal, delivery=delivery):
                got = compute_order_money(subtotal, delivery, gst_rate=DEFAULT_GST_RATE)
                self.assertEqual(_as_tuple(got), expected)

    def test_subtotal_is_returned_unchanged(self):
        raw = 100.1 + 200.2
        self.assertEqual(compute_order_money(raw, 0.0, gst_rate=DEFAULT_GST_RATE).subtotal, raw)

    def test_delivery_is_untaxed(self):
        a = compute_order_money(1000.0, 0.0, gst_rate=DEFAULT_GST_RATE)
        b = compute_order_money(1000.0, 40.0, gst_rate=DEFAULT_GST_RATE)
        self.assertEqual(a.tax, b.tax)
        self.assertEqual(b.total, 1220.0)

    def test_none_delivery_coerced_by_caller_as_zero_int(self):
        # The merge site passes `existing_order.deliveryCost or 0` (an int 0).
        m = compute_order_money(1003.25, 0, gst_rate=DEFAULT_GST_RATE)
        self.assertEqual((m.total, m.delivery_paise), (1183.83, 0))

    def test_result_is_frozen(self):
        m = compute_order_money(1.0, 0.0, gst_rate=DEFAULT_GST_RATE)
        with self.assertRaises(Exception):
            m.tax = 0.0  # type: ignore[misc]


class KnownGapWithQuoteTotalsTests(unittest.TestCase):
    def test_float_tax_differs_from_quote_totals_at_1003_25(self):
        # DELIBERATE PIN, not a target. Today order_money keeps the float
        # rounding orders.py has always used, so it gives 180.58 GST on
        # Rs 1003.25, while quote_totals (half-up on integer paise) gives
        # 180.59. #596 switches order_money to half-up paise in ONE change
        # once every call site uses it; this test flips then.
        order_tax = compute_order_money(1003.25, 0.0, gst_rate=DEFAULT_GST_RATE).tax
        quote_tax = compute_quote_group_snapshot(
            [{"calculatedPrice": 1003.25, "quantity": 1}], applicable_shipping=0.0
        )["taxAmount"]
        self.assertEqual(order_tax, 180.58)
        self.assertEqual(quote_tax, 180.59)


class EquivalenceSweepTests(unittest.TestCase):
    def test_matches_old_inline_formula_over_sweep(self):
        # Every subtotal from 0.00 to 5000.00 in 0.01 steps (p / 100 is the
        # nearest float to each cent value, as a stored rupee value is), plus
        # a few large and odd values. Tax does not depend on delivery, so the
        # full cent sweep runs at Rs 40 delivery; the other deliveries (none,
        # the merge site's int 0, an odd amount) run on every 7th cent.
        large = [
            9_999.99, 12_345.67, 99_999.995, 100_000.0, 250_000.25,
            1_000_000.01, 9_876_543.21, 0.1 + 0.2, 100.1 + 200.2,
        ]
        cents = [p / 100 for p in range(0, 500_001)]
        cases = [(s, 40.0) for s in cents + large]
        cases += [(s, d) for s in cents[::7] + large for d in (0.0, 0, 123.45)]
        mismatches = []
        for s, d in cases:
            got = _as_tuple(compute_order_money(s, d, gst_rate=DEFAULT_GST_RATE))
            want = _old_inline(s, d)
            if got != want:
                mismatches.append((s, d, got, want))
        self.assertGreater(len(cases), 700_000)
        self.assertEqual(mismatches[:5], [], f"{len(mismatches)} mismatches")


if __name__ == "__main__":
    unittest.main()
