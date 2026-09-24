"""#211: QuoteLineItemCreate must reject a quantity below 1 and a negative
price before anything reaches the database -- a zero/negative quantity
would otherwise become a zero/negative line_total in orders.py if the
quote were accepted. Pure: validates the request model, no DB."""
import os
import unittest

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from pydantic import ValidationError  # noqa: E402

from app.api.routes.quotes import QuoteLineItemCreate  # noqa: E402


class TestQuoteLineItemCreateFloors(unittest.TestCase):
    def test_zero_and_negative_quantity_rejected(self):
        for qty in (0, -1, -50):
            with self.assertRaises(ValidationError, msg=f"quantity={qty} must be rejected"):
                QuoteLineItemCreate(quantity=qty)

    def test_positive_quantity_and_default_accepted(self):
        self.assertEqual(QuoteLineItemCreate(quantity=3).quantity, 3)
        self.assertEqual(QuoteLineItemCreate().quantity, 1)

    def test_negative_price_rejected_zero_allowed(self):
        with self.assertRaises(ValidationError):
            QuoteLineItemCreate(calculatedPrice=-0.01)
        self.assertEqual(QuoteLineItemCreate(calculatedPrice=0.0).calculatedPrice, 0.0)


if __name__ == "__main__":
    unittest.main()
