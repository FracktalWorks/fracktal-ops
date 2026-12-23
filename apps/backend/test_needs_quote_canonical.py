import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.api.routes.customer import list_needs_quote_orders
from app.services.review_stage import (
    NEEDS_QUOTE,
    QUOTE_REJECTED,
    QUOTE_SENT,
    order_needs_staff_quote,
    review_stage,
)


def _make_order(
    order_id: str,
    order_number: str,
    *,
    status: str = "placed",
    review_before_payment: bool = True,
    review_stage_val: str | None = None,
):
    now = datetime(2026, 10, 16, 5, 0, tzinfo=timezone.utc)
    return SimpleNamespace(
        id=order_id,
        orderNumber=order_number,
        status=status,
        reviewBeforePayment=review_before_payment,
        reviewStage=review_stage_val,
        userId="cust-1",
        customerId="cust-1",
        customer=SimpleNamespace(
            id="cust-1",
            name="Asha",
            email="asha@example.com",
            phone="",
            company="",
            address="",
            city="",
            state="",
            pincode="",
        ),
        items=[],
        subtotal=500.0,
        totalAmount=590.0,
        createdAt=now,
        updatedAt=now,
        billingName="Asha",
        billingCompany=None,
        contactEmail="asha@example.com",
        contactPhone=None,
        deliveryLine1=None,
        deliveryLine2=None,
        deliveryCity=None,
        deliveryState=None,
        deliveryPincode=None,
        deliveryCountry=None,
        model_dump=lambda: {
            "id": order_id,
            "orderNumber": order_number,
            "status": status,
            "reviewBeforePayment": review_before_payment,
            "subtotal": 500.0,
            "totalAmount": 590.0,
            "createdAt": now.isoformat(),
            "customer": {"id": "cust-1", "name": "Asha", "email": "asha@example.com"},
            "items": [],
        },
    )


class TestCanonicalNeedsQuote(unittest.IsolatedAsyncioTestCase):
    def test_order_needs_staff_quote_canonical_rule(self):
        nq = _make_order("o-nq", "FW-NQ", status="placed", review_before_payment=True)
        rej = _make_order("o-rej", "FW-REJ", status="placed", review_before_payment=True)
        sent = _make_order("o-sent", "FW-SENT", status="placed", review_before_payment=True)
        prod = _make_order("o-prod", "FW-PROD", status="in_production", review_before_payment=False)
        draft = _make_order("o-draft", "FW-DRAFT", status="model_confirmed", review_before_payment=True)
        canc = _make_order("o-canc", "FW-CANC", status="cancelled", review_before_payment=True)
        deliv = _make_order("o-deliv", "FW-DELIV", status="delivered", review_before_payment=True)
        no_review = _make_order("o-nr", "FW-NR", status="placed", review_before_payment=False)

        self.assertTrue(order_needs_staff_quote(nq, []))
        self.assertEqual(review_stage(nq, []), NEEDS_QUOTE)

        rej_lines = [
            SimpleNamespace(orderId="o-rej", status="accepted", sentAt=None),
            SimpleNamespace(orderId="o-rej", status="rejected", sentAt=datetime.now(timezone.utc)),
        ]
        self.assertTrue(order_needs_staff_quote(rej, rej_lines))
        self.assertEqual(review_stage(rej, rej_lines), QUOTE_REJECTED)

        sent_lines = [
            SimpleNamespace(orderId="o-sent", status="accepted", sentAt=None),
            SimpleNamespace(orderId="o-sent", status="sent", sentAt=datetime.now(timezone.utc)),
        ]
        self.assertFalse(order_needs_staff_quote(sent, sent_lines))
        self.assertEqual(review_stage(sent, sent_lines), QUOTE_SENT)

        self.assertFalse(order_needs_staff_quote(prod, []))
        self.assertFalse(order_needs_staff_quote(draft, []))
        self.assertFalse(order_needs_staff_quote(canc, []))
        self.assertFalse(order_needs_staff_quote(deliv, []))
        self.assertFalse(order_needs_staff_quote(no_review, []))

    async def test_list_needs_quote_orders_returns_unique_canonical_set(self):
        o_nq = _make_order("o-nq", "FW-NQ")
        o_rej = _make_order("o-rej", "FW-REJ")
        o_sent = _make_order("o-sent", "FW-SENT")
        o_multi = _make_order("o-multi", "FW-MULTI")
        o_nolines = _make_order("o-nolines", "FW-NOLINES")

        quote_lines = [
            SimpleNamespace(orderId="o-nq", status="accepted", sentAt=None),
            SimpleNamespace(orderId="o-rej", status="accepted", sentAt=None),
            SimpleNamespace(orderId="o-rej", status="rejected", sentAt=datetime.now(timezone.utc)),
            SimpleNamespace(orderId="o-sent", status="sent", sentAt=datetime.now(timezone.utc)),
            SimpleNamespace(orderId="o-multi", status="accepted", sentAt=None),
            SimpleNamespace(orderId="o-multi", status="accepted", sentAt=None),
            SimpleNamespace(orderId="o-multi", status="accepted", sentAt=None),
        ]

        db_mock = MagicMock()
        # Simulate duplicate DB row to verify deduplication by order.id
        db_mock.order.find_many = AsyncMock(return_value=[o_nq, o_rej, o_sent, o_multi, o_nolines, o_nq])
        db_mock.quotelineitem.find_many = AsyncMock(return_value=quote_lines)

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.closed_draft_ids", AsyncMock(return_value=[])):
            result = await list_needs_quote_orders()

        returned_ids = [o["id"] for o in result["orders"]]
        self.assertEqual(result["count"], 4)
        self.assertEqual(returned_ids, ["o-nq", "o-rej", "o-multi", "o-nolines"])
        self.assertNotIn("o-sent", returned_ids)


if __name__ == "__main__":
    unittest.main()

