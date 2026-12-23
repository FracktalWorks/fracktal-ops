"""My Quotes shows a quote's discounts and Additional Services (#553, #559 review).

list_my_quotes read group_totals["snapshot"], but _quote_totals only returns
the snapshot when asked (include_snapshot=True), so the snapshot block never
ran. A one-part quote with a discount or an extra service showed the
undiscounted part price on My Quotes and a different total on its quote page.
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from app.api.routes import customer  # noqa: E402

SNAPSHOT = {
    "discountedSubtotal": 900.0, "taxAmount": 162.0, "shippingPrice": 0.0, "totalAmount": 1062.0,
    "discountPercent": 10.0, "discountAmount": 100.0, "customServicesSubtotal": 200.0,
}


async def fake_quote_totals(items, *, include_snapshot=False):
    """_quote_totals' contract: the revalidated snapshot only on request."""
    out = {"subtotal": 900.0, "taxAmount": 162.0, "shippingPrice": 0.0, "total": 1062.0}
    if include_snapshot:
        out["snapshot"] = SNAPSHOT
    return out


class MyQuotesSnapshot(unittest.IsolatedAsyncioTestCase):
    async def test_a_one_part_discounted_quote_shows_its_quoted_total(self):
        line = SimpleNamespace(id="q1", quoteGroupId="g1", order=None, createdAt="2026-12-22")
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[line])
        with patch.object(customer, "db", db), \
             patch.object(customer, "resolve_file_names", AsyncMock(return_value={})), \
             patch("app.api.routes.quotes._serialize_line_item",
                          lambda item, for_customer: {"id": item.id, "calculatedPrice": 800.0, "quantity": 1,
                                                      "createdAt": item.createdAt}), \
             patch("app.api.routes.quotes._quote_totals", fake_quote_totals):
            res = await customer.list_my_quotes(current_user={"id": "u1", "email": "c@example.com"})
        card = res["quotes"][0]
        self.assertEqual(card["totalAmount"], 1062.0)
        self.assertEqual(card["calculatedPrice"], 900.0)
        self.assertEqual(card["discountPercent"], 10.0)
        self.assertEqual(card["customServicesSubtotal"], 200.0)



class HalfPaisaRoundsUp(unittest.TestCase):
    def test_discount_and_tax_round_half_a_paisa_up_like_money_py(self):
        # #559 review: round() sent 100.5 paise to 100; money.py's to_paise
        # rounds half up, so the quote and its order/invoice could differ.
        from app.services.quote_totals import compute_quote_group_snapshot
        snap = compute_quote_group_snapshot([{"calculatedPrice": 10.05, "quantity": 1}], discount_percent=10.0)
        self.assertEqual(snap["discountAmountPaise"], 101)   # 1005 x 10% = 100.5
        # 904 paise x 18% GST = 162.72 -> 163; and a .5 case: 25 x 18% = 4.5 -> 5
        self.assertEqual(snap["taxAmountPaise"], 163)
        tiny = compute_quote_group_snapshot([{"calculatedPrice": 0.25, "quantity": 1}])
        self.assertEqual(tiny["taxAmountPaise"], 5)


if __name__ == "__main__":
    unittest.main()
