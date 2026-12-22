import unittest
from types import SimpleNamespace
from app.services.money import to_paise, from_paise, format_inr, preserve_or_calculate_delivery_cost


class TestMoneyUtils(unittest.TestCase):
    def test_to_paise(self):
        self.assertIsNone(to_paise(None))
        self.assertEqual(to_paise(0.0), 0)
        self.assertEqual(to_paise(100.0), 10000)
        self.assertEqual(to_paise(259.69), 25969)
        self.assertEqual(to_paise(12.345), 1235)  # Rounding check
        self.assertEqual(to_paise(12.344), 1234)

    def test_from_paise(self):
        self.assertIsNone(from_paise(None))
        self.assertEqual(from_paise(0), 0.0)
        self.assertEqual(from_paise(10000), 100.0)
        self.assertEqual(from_paise(25969), 259.69)

    def test_format_inr(self):
        self.assertEqual(format_inr(None), "₹0.00")
        self.assertEqual(format_inr(0), "₹0.00")
        self.assertEqual(format_inr(25969), "₹259.69")
        self.assertEqual(format_inr(123456789), "₹1,234,567.89")
        self.assertEqual(format_inr(25969, show_symbol=False), "259.69")

    def test_preserve_or_calculate_delivery_cost(self):
        item = SimpleNamespace(quantity=1, quoteLine=SimpleNamespace(filamentGrams=20.0))
        review_with_charge = SimpleNamespace(deliveryMethod="standard", reviewBeforePayment=True, deliveryCost=450.0)
        review_no_charge = SimpleNamespace(deliveryMethod="standard", reviewBeforePayment=True, deliveryCost=0.0)
        pickup = SimpleNamespace(deliveryMethod="pickup", reviewBeforePayment=True, deliveryCost=450.0)
        direct = SimpleNamespace(deliveryMethod="standard", reviewBeforePayment=False, deliveryCost=50.0)

        self.assertEqual(preserve_or_calculate_delivery_cost(review_with_charge, [item]), 450.0)
        self.assertEqual(preserve_or_calculate_delivery_cost(review_no_charge, [item]), 0.0)
        self.assertEqual(preserve_or_calculate_delivery_cost(pickup, [item]), 0.0)
        self.assertEqual(preserve_or_calculate_delivery_cost(direct, [item]), 40.0)


if __name__ == "__main__":
    unittest.main()
