"""The staff orders list carries the order page's production rule.

The staff Today page lists orders ready for production. It reads
productionBlockedReason from GET /api/customers/orders/all instead of keeping
a second copy of production_gate.py's rule in the browser. Staff only: a
customer's own list never gets it. No DB.
"""
import os
import unittest
from datetime import datetime, timezone

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.api.routes.customer import _serialize_order_summary  # noqa: E402


class FakeOrder:
    def __init__(self, **fields):
        base = dict(
            id="o1", orderNumber="FW-1", status="confirmed", userId="u1", customerId=None, customer=None,
            reviewBeforePayment=False, paymentMethod="bank_transfer", paidAt=None, sentToProductionAt=None,
            createdAt=datetime(2026, 12, 18, tzinfo=timezone.utc), items=[], projectName=None,
        )
        base.update(fields)
        self.__dict__.update(base)

    def model_dump(self):
        return dict(self.__dict__)

    def __getattr__(self, name):  # any other field the serializer reads: not set
        return None


def serialize(order, staff=True):
    return _serialize_order_summary(order, {}, is_staff=staff, current_user={"id": "u1", "role": "internal" if staff else "customer"})


class StaffListProductionGate(unittest.TestCase):
    def test_a_paid_order_is_not_blocked(self):
        out = serialize(FakeOrder(paidAt=datetime(2026, 12, 19, tzinfo=timezone.utc)))
        self.assertIn("productionBlockedReason", out)
        self.assertIsNone(out["productionBlockedReason"])

    def test_an_unpaid_bank_transfer_order_is_blocked_with_the_order_page_reason(self):
        out = serialize(FakeOrder())
        self.assertIn("no payment is recorded yet", out["productionBlockedReason"])

    def test_an_unpaid_review_order_is_blocked(self):
        out = serialize(FakeOrder(reviewBeforePayment=True, status="quote_approved"))
        self.assertIn("submitted for review", out["productionBlockedReason"])

    def test_an_order_already_sent_has_no_reason(self):
        out = serialize(FakeOrder(sentToProductionAt=datetime(2026, 12, 20, tzinfo=timezone.utc)))
        self.assertIsNone(out["productionBlockedReason"])

    def test_a_customer_list_never_gets_it(self):
        out = serialize(FakeOrder(), staff=False)
        self.assertNotIn("productionBlockedReason", out)


if __name__ == "__main__":
    unittest.main()
