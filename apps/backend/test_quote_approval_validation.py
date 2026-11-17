"""Tests for Issue 5: Prevent approving an order with ₹0 or unpriced printable parts."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException
from app.api.routes import customer


class TestQuoteApprovalValidation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.staff_user = {"id": "staff-1", "role": "internal", "email": "engineer@fracktal.in"}
        self.customer_user = {"id": "cust-1", "role": "customer", "email": "customer@example.com"}

    async def test_cannot_approve_order_when_all_parts_unprintable(self):
        """If all items are marked Cannot Print, approval must fail with 400."""
        unprintable_item = SimpleNamespace(
            id="item-1",
            fileName="casing.stl",
            unitPrice=0.0,
            totalPrice=0.0,
            reviewReason="Cannot be printed: Wall thickness too thin",
            quantity=1,
            folderPath="http://storage/casing.stl"
        )
        fake_order = SimpleNamespace(
            id="ord-1",
            orderNumber="FW-101",
            userId="cust-1",
            customerId="cust-1",
            customer=SimpleNamespace(id="cust-1", email="customer@example.com", name="Customer"),
            status="placed",
            subtotal=0.0,
            totalAmount=0.0,
            items=[unprintable_item],
            quoteLineItems=[],
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=fake_order)

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.approve_order_quote(
                    order_id="ord-1",
                    current_user=self.staff_user
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("no printable parts", ctx.exception.detail.lower())

    async def test_cannot_approve_order_when_printable_parts_unpriced(self):
        """If printable items have ₹0 price, approval must fail with 400."""
        unpriced_printable_item = SimpleNamespace(
            id="item-2",
            fileName="bracket.stl",
            unitPrice=0.0,
            totalPrice=0.0,
            reviewReason=None,
            quantity=1,
            folderPath="http://storage/bracket.stl"
        )
        fake_order = SimpleNamespace(
            id="ord-2",
            orderNumber="FW-102",
            userId="cust-1",
            customerId="cust-1",
            customer=SimpleNamespace(id="cust-1", email="customer@example.com", name="Customer"),
            status="placed",
            subtotal=0.0,
            totalAmount=0.0,
            items=[unpriced_printable_item],
            quoteLineItems=[],
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=fake_order)

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.approve_order_quote(
                    order_id="ord-2",
                    current_user=self.staff_user
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("unpriced printable part", ctx.exception.detail.lower())

    async def test_cannot_approve_order_when_subtotal_is_zero(self):
        """If subtotal or totalAmount is 0, approval must fail with 400."""
        zero_price_item = SimpleNamespace(
            id="item-3",
            fileName="base.stl",
            unitPrice=0.0,
            totalPrice=0.0,
            reviewReason=None,
            quantity=1,
            folderPath="http://storage/base.stl"
        )
        fake_order = SimpleNamespace(
            id="ord-3",
            orderNumber="FW-103",
            userId="cust-1",
            customerId="cust-1",
            customer=SimpleNamespace(id="cust-1", email="customer@example.com", name="Customer"),
            status="placed",
            subtotal=0.0,
            totalAmount=0.0,
            items=[zero_price_item],
            quoteLineItems=[],
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=fake_order)

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.approve_order_quote(
                    order_id="ord-3",
                    current_user=self.staff_user
                )
            self.assertEqual(ctx.exception.status_code, 400)

    async def test_can_approve_order_when_printable_parts_are_priced(self):
        """When printable items are priced > 0, quote approval succeeds."""
        priced_item = SimpleNamespace(
            id="item-4",
            fileName="bracket.stl",
            unitPrice=500.0,
            totalPrice=500.0,
            reviewReason=None,
            quantity=1,
            folderPath="http://storage/bracket.stl"
        )
        fake_order = SimpleNamespace(
            id="ord-4",
            orderNumber="FW-104",
            userId="cust-1",
            customerId="cust-1",
            customer=SimpleNamespace(id="cust-1", email="customer@example.com", name="Customer"),
            status="placed",
            subtotal=500.0,
            totalAmount=590.0,
            items=[priced_item],
            quoteLineItems=[],
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=fake_order)
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])
        db_mock.order.update = AsyncMock()
        db_mock.activitylog.create = AsyncMock()

        with patch.object(customer, "db", db_mock):
            res = await customer.approve_order_quote(
                order_id="ord-4",
                current_user=self.staff_user
            )
            self.assertTrue(res["success"])
            self.assertEqual(res["status"], "quote_approved")
            db_mock.order.update.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()

