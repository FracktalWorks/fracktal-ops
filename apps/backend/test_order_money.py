"""services/order_money.py (#596 step 1, phase A).

These tests pin TODAY's order-money outputs, float rounding included. When
#596 switches the module to half-up paise in one change, the golden vectors
and the known-gap test below change with it, on purpose.
"""
import unittest

from app.services.money import DEFAULT_GST_RATE
from app.services.order_money import OrderMoney, compute_order_money
from app.services.quote_totals import compute_quote_group_snapshot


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
    # Half-paisa boundaries: subtotals ending in .25 or .75 are the only
    # ones where 18% GST lands on exactly half a paisa, so they are where
    # float rounding and quote_totals' half-up paise disagree (about 1.5%
    # of cent values, all of them on these boundaries). Pinned to TODAY's
    # float results; they change in the #596 half-up switch.
    ((0.75, 40.0), (0.75, 0.14, 40.0, 40.89, 75, 14, 4000, 4089)),
    ((12.25, 40.0), (12.25, 2.21, 40.0, 54.46, 1225, 221, 4000, 5446)),
    ((2499.75, 40.0), (2499.75, 449.95, 40.0, 2989.7, 249975, 44995, 4000, 298970)),
    ((4999.25, 40.0), (4999.25, 899.87, 40.0, 5939.12, 499925, 89987, 4000, 593912)),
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


# No sweep against a copy of the old formula: compute_order_money IS that
# formula, so such a sweep compares the function with itself and cannot
# fail. What proves phase A is the call-site diff, the golden vectors
# above, and the unchanged orders.py suites (test_orders_service,
# test_order_file_promotion and the others that exercise
# create_order_from_quote_lines). The parity sweep that matters is the
# phase-B one: the half-paisa boundary set checked against quote_totals.


if __name__ == "__main__":
    unittest.main()
