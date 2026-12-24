"""Tests for Quote Approval and Rejection Security, Validation, and Config Preservation.

Covers review requirements:
1. Secure quote approval and rejection (auth, ownership by userId, no guest email matching).
2. Prevent approval without a staff-created quote (at least 1 sent/viewed quote line).
3. Validate order status transitions (placed/model_confirmed allowed; cancelled/in_production rejected).
4. Preserve original quote-line configuration during send-quote.
5. Canonical unprintable checking.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException
from app.api.routes import customer
from prisma.enums import QuoteStatus, OrderStatus


class TestQuoteApprovalValidation(unittest.IsolatedAsyncioTestCase):
    def _no_payment_by_default(self):
        # The payment lookup reads its own db handle: no payment unless a test
        # says so (an error there now stops the request instead of passing).
        p = patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
        p.start()
        self.addCleanup(p.stop)

    def setUp(self):
        self._no_payment_by_default()
        self.staff_user = {"id": "staff-1", "role": "internal", "email": "engineer@fracktal.in"}
        self.owner_user = {"id": "cust-1", "role": "customer", "email": "customer@example.com"}
        self.other_user = {"id": "cust-2", "role": "customer", "email": "other@example.com"}
        self.imposter_user = {"id": "cust-3", "role": "customer", "email": "customer@example.com"}

    def _sample_quote_line(self, qid="ql-1", status=QuoteStatus.sent, price=500.0, config=None):
        return SimpleNamespace(
            id=qid,
            quoteGroupId="group-1",
            orderId="ord-1",
            quantity=1,
            calculatedPrice=price,
            calculatedPricePaise=int(price * 100),
            taxAmount=90.0,
            status=status,
            folderPath="http://storage/bracket.stl",
            configJson=config or {"layerHeight": 0.2, "infillPercent": 20, "orientation": "flat"},
        )

    async def test_cannot_approve_order_when_all_parts_unprintable(self):
        """If all items are marked Cannot Print, approval must fail with 400."""
        unprintable_item = SimpleNamespace(
            id="item-1",
            fileName="casing.stl",
            unitPrice=0.0,
            totalPrice=0.0,
            cannotPrint=True,
            operatorNotes="Wall thickness too thin",
            reviewReason="cannot_print",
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
        # Even with a sent quote line, unpriced order items block approval
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[self._sample_quote_line()])

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.approve_order_quote(
                    order_id="ord-2",
                    current_user=self.staff_user
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("unpriced printable part", ctx.exception.detail.lower())

    async def test_cannot_approve_order_without_staff_created_quote(self):
        """Requirement 2: Approval fails with 400 if no sent/viewed quote lines exist."""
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
        # No staff quote lines exist in sent/viewed state
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.approve_order_quote(
                    order_id="ord-4",
                    current_user=self.owner_user
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("without a staff-created quote", ctx.exception.detail.lower())

    async def test_unauthorized_user_cannot_approve_quote(self):
        """Requirement 1: Non-owner customer cannot approve quote (403)."""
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
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=fake_order)

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.approve_order_quote(
                    order_id="ord-4",
                    current_user=self.other_user
                )
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("not authorized", ctx.exception.detail.lower())

    async def test_matching_email_cannot_take_over_different_user_id(self):
        """Requirement 1: Matching email claim without matching order.userId is rejected with 403."""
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
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=fake_order)

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                # User has same email "customer@example.com" but distinct ID "cust-3"
                await customer.approve_order_quote(
                    order_id="ord-4",
                    current_user=self.imposter_user
                )
            self.assertEqual(ctx.exception.status_code, 403)

    async def test_guest_order_cannot_be_approved_by_arbitrary_customer(self):
        """Requirement 1: Order without userId cannot be approved by a customer."""
        priced_item = SimpleNamespace(
            id="item-4",
            fileName="bracket.stl",
            unitPrice=500.0,
            totalPrice=500.0,
            reviewReason=None,
            quantity=1,
            folderPath="http://storage/bracket.stl"
        )
        guest_order = SimpleNamespace(
            id="ord-guest",
            orderNumber="FW-GUEST",
            userId=None,
            customerId="cust-1",
            customer=SimpleNamespace(id="cust-1", email="customer@example.com", name="Customer"),
            status="placed",
            subtotal=500.0,
            totalAmount=590.0,
            items=[priced_item],
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=guest_order)

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.approve_order_quote(
                    order_id="ord-guest",
                    current_user=self.owner_user
                )
            self.assertEqual(ctx.exception.status_code, 403)

    async def test_invalid_status_transition_cannot_approve_quote(self):
        """Requirement 3: Approval is rejected if order status is cancelled or in_production."""
        priced_item = SimpleNamespace(
            id="item-4",
            fileName="bracket.stl",
            unitPrice=500.0,
            totalPrice=500.0,
            reviewReason=None,
            quantity=1,
            folderPath="http://storage/bracket.stl"
        )
        cancelled_order = SimpleNamespace(
            id="ord-cancelled",
            orderNumber="FW-CANCELLED",
            userId="cust-1",
            customerId="cust-1",
            customer=SimpleNamespace(id="cust-1", email="customer@example.com", name="Customer"),
            status="cancelled",
            subtotal=500.0,
            totalAmount=590.0,
            items=[priced_item],
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=cancelled_order)

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.approve_order_quote(
                    order_id="ord-cancelled",
                    current_user=self.owner_user
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("can no longer be accepted. order status: cancelled", ctx.exception.detail.lower())

    async def test_valid_approval_flow_succeeds(self):
        """Valid quote approval transitions quote lines and syncs order pricing."""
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
        )
        quote_line = self._sample_quote_line()

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=fake_order)
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[quote_line])
        db_mock.quotelineitem.update = AsyncMock()
        db_mock.order.update = AsyncMock()
        db_mock.activitylog.create = AsyncMock()

        tx_mock = MagicMock()
        tx_mock.__aenter__ = AsyncMock(return_value=tx_mock)
        tx_mock.__aexit__ = AsyncMock(return_value=None)
        tx_mock.quotelineitem = MagicMock()
        tx_mock.quotelineitem.update_many = AsyncMock(return_value=1)
        tx_mock.order.update_many = AsyncMock(return_value=1)  # the conditional claim (#487)
        tx_mock.activitylog.create = AsyncMock()
        db_mock.tx = MagicMock(return_value=tx_mock)

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", new_callable=AsyncMock) as mock_sync:
            res = await customer.approve_order_quote(
                order_id="ord-4",
                current_user=self.owner_user
            )
            self.assertTrue(res["success"])
            self.assertEqual(res["status"], "quote_approved")
            tx_mock.quotelineitem.update_many.assert_awaited_once()
            mock_sync.assert_awaited_once()

    async def test_send_quote_preserves_existing_config_json(self):
        """Requirement 4: send_order_quote preserves original configJson on existing quote lines."""
        priced_item = SimpleNamespace(
            id="item-5",
            fileName="gear.stl",
            unitPrice=350.0,
            totalPrice=350.0,
            reviewReason=None,
            quantity=1,
            color="black",
            folderPath="http://storage/gear.stl",
            quoteLineId="ql-5",
        )
        fake_order = SimpleNamespace(
            id="ord-5",
            orderNumber="FW-105",
            customerId="cust-1",
            customer=SimpleNamespace(id="cust-1", email="customer@example.com", name="Customer"),
            totalAmount=350.0,
            items=[priced_item],
        )
        existing_quote_line = SimpleNamespace(
            id="ql-5",
            configJson={
                "layerHeight": 0.16,
                "infillDensity": 40,
                "infillPattern": "gyroid",
                "rotationAngles": [0, 90, 0],
                "printerFamily": "Pro4",
            }
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=fake_order)

        tx_mock = MagicMock()
        tx_mock.__aenter__ = AsyncMock(return_value=tx_mock)
        tx_mock.__aexit__ = AsyncMock(return_value=None)
        tx_mock.quotelineitem = MagicMock()
        tx_mock.quotelineitem.update_many = AsyncMock()
        tx_mock.quotelineitem.find_unique = AsyncMock(return_value=existing_quote_line)
        created_quote_line = SimpleNamespace(id="new-ql-5")
        tx_mock.quotelineitem.create = AsyncMock(return_value=created_quote_line)
        tx_mock.orderitem = MagicMock()
        tx_mock.orderitem.update = AsyncMock()
        tx_mock.activitylog = MagicMock()
        tx_mock.activitylog.create = AsyncMock()
        db_mock.tx = MagicMock(return_value=tx_mock)

        with patch.object(customer, "db", db_mock), \
             patch("app.services.email.send_email_async", new_callable=AsyncMock):
            res = await customer.send_order_quote(
                order_id="ord-5",
                current_user=self.staff_user
            )
            self.assertTrue(res["success"])
            tx_mock.quotelineitem.create.assert_awaited_once()
            call_kwargs = tx_mock.quotelineitem.create.call_args[1]
            saved_config = call_kwargs["data"]["configJson"].data

            # Original slicing parameters must survive untouched
            self.assertEqual(saved_config["layerHeight"], 0.16)
            self.assertEqual(saved_config["infillDensity"], 40)
            self.assertEqual(saved_config["infillPattern"], "gyroid")
            self.assertEqual(saved_config["rotationAngles"], [0, 90, 0])
            self.assertEqual(saved_config["printerFamily"], "Pro4")
            # And new quote metadata was added
            self.assertEqual(saved_config["priceSource"], "manual")
            self.assertEqual(saved_config["pricedBy"], "engineer@fracktal.in")


if __name__ == "__main__":
    unittest.main()
