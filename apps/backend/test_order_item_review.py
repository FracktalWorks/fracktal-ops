from prisma.enums import QuoteStatus
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock, MagicMock
from app.api.routes.customer import (
    update_order_item_review,
    OrderItemReviewUpdate,
    send_order_quote,
    approve_order_quote,
    recall_order_quote,
)
from fastapi import HTTPException

class DummyItem:
    def __init__(self, id, orderId, quantity, unitPrice=0.0, totalPrice=0.0, fileName="part.stl", reviewReason=None, operatorNotes=None, cannotPrint=False, grams=None):
        # An order item's weight comes from its quote line (filamentGrams).
        self.quoteLine = SimpleNamespace(filamentGrams=grams) if grams is not None else None
        self.id = id
        self.orderId = orderId
        self.quantity = quantity
        self.unitPrice = unitPrice
        self.totalPrice = totalPrice
        self.fileName = fileName
        self.reviewReason = reviewReason
        self.operatorNotes = operatorNotes
        self.cannotPrint = cannotPrint

    def dict(self):
        return {
            "id": self.id,
            "orderId": self.orderId,
            "quantity": self.quantity,
            "unitPrice": self.unitPrice,
            "totalPrice": self.totalPrice,
            "fileName": self.fileName,
            "reviewReason": self.reviewReason,
            "operatorNotes": self.operatorNotes,
        }

class DummyOrder:
    def __init__(self, id, items=None, subtotal=0.0, taxAmount=0.0, totalAmount=0.0, deliveryCost=0.0, status="placed", orderNumber="FW-1", quoteLineItems=None, reviewBeforePayment=True, deliveryMethod="standard"):
        self.id = id
        self.deliveryMethod = deliveryMethod
        self.items = items or []
        self.subtotal = subtotal
        self.taxAmount = taxAmount
        self.totalAmount = totalAmount
        self.deliveryCost = deliveryCost
        self.status = status
        self.orderNumber = orderNumber
        self.quoteLineItems = quoteLineItems or []
        self.reviewBeforePayment = reviewBeforePayment

class TestOrderItemReview(unittest.IsolatedAsyncioTestCase):
    def _no_payment_by_default(self):
        # The payment lookup reads its own db handle: no payment unless a test
        # says so (an error there now stops the request instead of passing).
        p = patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
        p.start()
        self.addCleanup(p.stop)

    def setUp(self):
        self._no_payment_by_default()
    @patch("app.api.routes.customer.db.activitylog")
    @patch("app.api.routes.customer.db.orderitem")
    @patch("app.api.routes.customer.db.order")
    async def test_price_order_item_recalculates_order_totals(self, mock_order, mock_orderitem, mock_activitylog):
        item1 = DummyItem(id="item_1", orderId="ord_1", quantity=2, unitPrice=0.0, totalPrice=0.0, fileName="bracket.stl")
        order = DummyOrder(
            id="ord_1",
            items=[item1],
            subtotal=0.0,
            taxAmount=0.0,
            totalAmount=0.0,
            deliveryCost=50.0,
            reviewBeforePayment=False,
        )

        # Mock order retrieval
        mock_order.find_unique = AsyncMock(side_effect=[order, DummyOrder(id="ord_1", subtotal=500.0, taxAmount=90.0, totalAmount=640.0)])
        mock_orderitem.update = AsyncMock()
        mock_order.update = AsyncMock()
        mock_activitylog.create = AsyncMock()

        # After item update, all_items returns updated item with unitPrice 250, totalPrice 500
        item1_updated = DummyItem(id="item_1", orderId="ord_1", quantity=2, unitPrice=250.0, totalPrice=500.0, fileName="bracket.stl")
        mock_orderitem.find_many = AsyncMock(return_value=[item1_updated])
        mock_orderitem.find_unique = AsyncMock(return_value=item1_updated)

        body = OrderItemReviewUpdate(unitPrice=250.0, cannotPrint=False)
        result = await update_order_item_review(
            order_id="ord_1",
            item_id="item_1",
            body=body,
            current_user={"id": "staff_1", "role": "admin"}
        )

        self.assertTrue(result["success"])
        # Check item update
        mock_orderitem.update.assert_called_once()
        update_data = mock_orderitem.update.call_args[1]["data"]
        self.assertEqual(update_data["unitPrice"], 250.0)
        self.assertEqual(update_data["totalPrice"], 500.0)
        self.assertIsNone(update_data["reviewReason"])
        self.assertIsNone(update_data["operatorNotes"])

        # Check order update (subtotal=500, tax=90; the part has no weight, so
        # delivery is the Rs 40 minimum, as at checkout: total 500+40+90=630)
        mock_order.update.assert_called_once()
        order_update_data = mock_order.update.call_args[1]["data"]
        self.assertEqual(order_update_data["subtotal"], 500.0)
        self.assertEqual(order_update_data["taxAmount"], 90.0)
        self.assertEqual(order_update_data["deliveryCost"], 40.0)
        self.assertEqual(order_update_data["totalAmount"], 630.0)

        # Check activity log created
        mock_activitylog.create.assert_called_once()
        log_data = mock_activitylog.create.call_args[1]["data"]
        self.assertEqual(log_data["userId"], "staff_1")
        self.assertEqual(log_data["action"], "item_price_updated")
        self.assertEqual(log_data["details"].data["unitPrice"], 250.0)

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.activitylog")
    @patch("app.api.routes.customer.db.orderitem")
    @patch("app.api.routes.customer.db.order")
    async def test_mark_item_cannot_print_with_note(self, mock_order, mock_orderitem, mock_activitylog):
        item1 = DummyItem(id="item_2", orderId="ord_1", quantity=1, unitPrice=1000.0, totalPrice=1000.0, fileName="fragile.stl")
        order = DummyOrder(id="ord_1", items=[item1], subtotal=1000.0, taxAmount=180.0, totalAmount=1180.0, deliveryCost=0.0)

        mock_order.find_unique = AsyncMock(return_value=order)
        mock_orderitem.update = AsyncMock()
        mock_order.update = AsyncMock()
        mock_activitylog.create = AsyncMock()
        updated_item = DummyItem(
            id="item_2",
            orderId="ord_1",
            quantity=1,
            unitPrice=0.0,
            totalPrice=0.0,
            fileName="fragile.stl",
            cannotPrint=True,
            reviewReason="cannot_print",
            operatorNotes="Thin walls below 0.8mm"
        )
        mock_orderitem.find_unique = AsyncMock(return_value=updated_item)
        mock_orderitem.find_many = AsyncMock(return_value=[updated_item])

        body = OrderItemReviewUpdate(cannotPrint=True, note="Thin walls below 0.8mm")
        result = await update_order_item_review(
            order_id="ord_1",
            item_id="item_2",
            body=body,
            current_user={"id": "staff_2", "role": "admin"}
        )

        self.assertTrue(result["success"])
        mock_orderitem.update.assert_called_once()
        item_data = mock_orderitem.update.call_args[1]["data"]
        self.assertEqual(item_data["reviewReason"], "cannot_print")
        self.assertEqual(item_data["operatorNotes"], "Thin walls below 0.8mm")
        self.assertEqual(item_data["unitPrice"], 0.0)
        self.assertEqual(item_data["totalPrice"], 0.0)
        self.assertEqual(item_data["unitPricePaise"], 0)
        self.assertEqual(item_data["totalPricePaise"], 0)

        # Order totals should be zeroed out since the only item cannot be printed
        mock_order.update.assert_called_once()
        order_data = mock_order.update.call_args[1]["data"]
        self.assertEqual(order_data["subtotal"], 0.0)
        self.assertEqual(order_data["taxAmount"], 0.0)
        self.assertEqual(order_data["totalAmount"], 0.0)

        mock_activitylog.create.assert_called_once()
        log_data = mock_activitylog.create.call_args[1]["data"]
        self.assertEqual(log_data["action"], "item_marked_unprintable")
        self.assertEqual(log_data["userId"], "staff_2")
        self.assertEqual(log_data["details"].data["note"], "Thin walls below 0.8mm")

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.activitylog")
    @patch("app.api.routes.customer.db.orderitem")
    @patch("app.api.routes.customer.db.order")
    async def test_cannot_print_deducts_price_from_multi_item_order(self, mock_order, mock_orderitem, mock_activitylog):
        # Order with 2 items: item 1 (₹1000) and item 2 (₹500), delivery ₹50
        item1 = DummyItem(id="item_1", orderId="ord_1", quantity=1, unitPrice=1000.0, totalPrice=1000.0, fileName="broken.stl", grams=5000.0)
        item2 = DummyItem(id="item_2", orderId="ord_1", quantity=1, unitPrice=500.0, totalPrice=500.0, fileName="ok.stl", grams=1000.0)
        order = DummyOrder(
            id="ord_1",
            items=[item1, item2],
            subtotal=1500.0,
            taxAmount=270.0,
            totalAmount=1820.0,
            deliveryCost=50.0,
            reviewBeforePayment=False,
        )

        mock_order.find_unique = AsyncMock(return_value=order)
        mock_orderitem.update = AsyncMock()
        mock_order.update = AsyncMock()
        mock_activitylog.create = AsyncMock()

        # After item 1 is marked cannot print, item 1 has totalPrice 0.0, item 2 retains 500.0
        item1_zeroed = DummyItem(id="item_1", orderId="ord_1", quantity=1, unitPrice=0.0, totalPrice=0.0, fileName="broken.stl",
                                 reviewReason="cannot_print", grams=5000.0)
        mock_orderitem.find_many = AsyncMock(return_value=[item1_zeroed, item2])
        mock_orderitem.find_unique = AsyncMock(return_value=item1_zeroed)

        body = OrderItemReviewUpdate(cannotPrint=True, note="Wall thickness is 0.3mm")
        result = await update_order_item_review(
            order_id="ord_1",
            item_id="item_1",
            body=body,
            current_user={"id": "staff_engineer", "role": "admin"}
        )

        self.assertTrue(result["success"])
        # Check item 1 zeroed
        item_data = mock_orderitem.update.call_args[1]["data"]
        self.assertEqual(item_data["unitPrice"], 0.0)
        self.assertEqual(item_data["totalPrice"], 0.0)

        # Subtotal 1500 -> 500, tax 90. Delivery follows the printable parts'
        # weight only: 1000 g x 1.2 / 1000 x Rs 80 = Rs 96 (the 5 kg part that
        # can't be printed no longer ships). Total 500 + 90 + 96 = 686.
        mock_order.update.assert_called_once()
        order_update = mock_order.update.call_args[1]["data"]
        self.assertEqual(order_update["subtotal"], 500.0)
        self.assertEqual(order_update["subtotalPaise"], 50000)
        self.assertEqual(order_update["taxAmount"], 90.0)
        self.assertEqual(order_update["taxAmountPaise"], 9000)
        self.assertEqual(order_update["deliveryCost"], 96.0)
        self.assertEqual(order_update["deliveryCostPaise"], 9600)
        self.assertEqual(order_update["totalAmount"], 686.0)
        self.assertEqual(order_update["totalAmountPaise"], 68600)

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.order")
    async def test_item_not_found_raises_404(self, mock_order):
        order = DummyOrder(id="ord_1", items=[])
        mock_order.find_unique = AsyncMock(return_value=order)

        body = OrderItemReviewUpdate(unitPrice=100.0)
        with self.assertRaises(HTTPException) as ctx:
            await update_order_item_review(order_id="ord_1", item_id="nonexistent", body=body)
        self.assertEqual(ctx.exception.status_code, 404)

    @patch("app.api.routes.customer.db")
    async def test_send_order_quote_creates_quote_lines(self, mock_db):
        item1 = DummyItem(id="item_1", orderId="ord_1", quantity=1, unitPrice=450.0, totalPrice=450.0, fileName="bracket.stl")
        item1.folderPath = "uploads/bracket.stl"
        item1.color = "black"
        item1.quoteLineId = None

        item2 = DummyItem(id="item_2", orderId="ord_1", quantity=1, unitPrice=0.0, totalPrice=0.0, fileName="broken.stl", cannotPrint=True, reviewReason="cannot_print", operatorNotes="Thin wall")
        item2.folderPath = "uploads/broken.stl"
        item2.color = "white"
        item2.quoteLineId = None

        order = DummyOrder(
            id="ord_1",
            items=[item1, item2],
            subtotal=450.0,
            taxAmount=81.0,
            totalAmount=531.0,
            deliveryCost=0.0
        )
        order.orderNumber = "FW-TEST1"
        order.customerId = "cust_1"
        order.customer = None

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_tx = AsyncMock()
        mock_db.tx.return_value.__aenter__.return_value = mock_tx
        mock_tx.quotelineitem.update_many = AsyncMock()
        mock_created_line = SimpleNamespace(id="ql_new_1")
        mock_tx.quotelineitem.create = AsyncMock(return_value=mock_created_line)
        mock_tx.orderitem.update = AsyncMock()
        mock_tx.activitylog.create = AsyncMock()

        result = await send_order_quote(
            order_id="ord_1",
            current_user={"id": "staff_1", "email": "staff@fracktal.in", "role": "admin"}
        )

        self.assertTrue(result["success"])
        self.assertEqual(result["reviewStage"], "quote_sent")
        # Check quotelineitem.create called for printable item1
        mock_tx.quotelineitem.create.assert_called_once()
        create_data = mock_tx.quotelineitem.create.call_args[1]["data"]
        self.assertEqual(create_data["calculatedPrice"], 450.0)
        self.assertIsNotNone(create_data["sentAt"])
        self.assertEqual(create_data["sentById"], "staff_1")

        # Check excluded parts recorded broken.stl
        excluded = create_data["configJson"].data["excludedParts"]
        self.assertEqual(len(excluded), 1)
        self.assertEqual(excluded[0]["fileName"], "broken.stl")

    @patch("app.api.routes.customer.db")
    async def test_send_order_quote_sends_notification_email_to_customer(self, mock_db):
        item1 = DummyItem(id="item_1", orderId="ord_email_1", quantity=1, unitPrice=450.0, totalPrice=450.0, fileName="bracket.stl")
        item1.folderPath = "uploads/bracket.stl"
        item1.color = "black"
        item1.quoteLineId = None

        order = DummyOrder(
            id="ord_email_1",
            items=[item1],
            subtotal=450.0,
            taxAmount=81.0,
            totalAmount=531.0,
            deliveryCost=0.0
        )
        order.orderNumber = "FW-EMAIL-TEST"
        order.customerId = "cust_email_1"
        order.contactEmail = "alice@example.com"
        order.billingName = "Alice Smith"
        order.customer = SimpleNamespace(email="alice@example.com", name="Alice Smith")

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_tx = AsyncMock()
        mock_db.tx.return_value.__aenter__.return_value = mock_tx
        mock_tx.quotelineitem.update_many = AsyncMock()
        mock_created_line = SimpleNamespace(id="ql_email_1")
        mock_tx.quotelineitem.create = AsyncMock(return_value=mock_created_line)
        mock_tx.orderitem.update = AsyncMock()
        mock_tx.activitylog.create = AsyncMock()

        mock_send_email = AsyncMock()
        mock_support_identity = AsyncMock(return_value=("support@fracktal.in", "Fracktal Works", "support@fracktal.in"))

        with patch("app.services.email.send_email_async", mock_send_email), \
             patch("app.services.email_identity.support_identity", mock_support_identity):
            result = await send_order_quote(
                order_id="ord_email_1",
                current_user={"id": "staff_1", "email": "staff@fracktal.in", "role": "admin"}
            )

        self.assertTrue(result["success"])
        self.assertEqual(result["reviewStage"], "quote_sent")
        mock_send_email.assert_called_once()
        call_kwargs = mock_send_email.call_args[1]
        self.assertEqual(call_kwargs["to"], "alice@example.com")
        self.assertIn("FW-EMAIL-TEST", call_kwargs["subject"])
        self.assertIn("531.00", call_kwargs["body"])
        self.assertIn("/order/ord_email_1", call_kwargs["body"])

    async def _quote_email_body(self, mock_db, online_payments: bool) -> str:
        item = DummyItem(id="item_1", orderId="ord_pay_1", quantity=1, unitPrice=450.0, totalPrice=450.0, fileName="bracket.stl")
        item.folderPath, item.color, item.quoteLineId = "uploads/bracket.stl", "black", None
        order = DummyOrder(id="ord_pay_1", items=[item], subtotal=450.0, taxAmount=81.0, totalAmount=531.0, deliveryCost=0.0)
        order.orderNumber, order.customerId = "FW-PAY-TEST", "cust_1"
        order.contactEmail, order.billingName = "alice@example.com", "Alice Smith"
        order.customer = SimpleNamespace(email="alice@example.com", name="Alice Smith")
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_tx = AsyncMock()
        mock_db.tx.return_value.__aenter__.return_value = mock_tx
        mock_tx.quotelineitem.create = AsyncMock(return_value=SimpleNamespace(id="ql_1"))
        send = AsyncMock()
        with patch("app.services.email.send_email_async", send), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=(None, None, None))), \
             patch("app.api.routes.customer.online_payments_enabled", AsyncMock(return_value=online_payments)):
            await send_order_quote(order_id="ord_pay_1", current_user={"id": "staff_1", "role": "admin"})
        return send.call_args[1]["body"]

    @patch("app.api.routes.customer.db")
    async def test_quote_email_promises_no_payment_step_while_online_payment_is_off(self, mock_db):
        body = await self._quote_email_body(mock_db, online_payments=False)
        self.assertNotIn("proceed to payment", body)
        self.assertIn("our team will send you payment details", body)
        self.assertIn("/order/ord_pay_1", body)

    @patch("app.api.routes.customer.db")
    async def test_quote_email_points_to_payment_while_online_payment_is_on(self, mock_db):
        body = await self._quote_email_body(mock_db, online_payments=True)
        self.assertIn("proceed to payment", body)

    @patch("app.api.routes.customer.db")
    async def test_send_order_quote_succeeds_even_if_email_fails(self, mock_db):
        item1 = DummyItem(id="item_1", orderId="ord_email_2", quantity=1, unitPrice=450.0, totalPrice=450.0, fileName="bracket.stl")
        item1.folderPath = "uploads/bracket.stl"
        item1.color = "black"
        item1.quoteLineId = None

        order = DummyOrder(
            id="ord_email_2",
            items=[item1],
            subtotal=450.0,
            taxAmount=81.0,
            totalAmount=531.0,
            deliveryCost=0.0
        )
        order.orderNumber = "FW-EMAIL-FAIL"
        order.customerId = "cust_email_2"
        order.contactEmail = "bob@example.com"
        order.billingName = "Bob"
        order.customer = SimpleNamespace(email="bob@example.com", name="Bob")

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_tx = AsyncMock()
        mock_db.tx.return_value.__aenter__.return_value = mock_tx
        mock_tx.quotelineitem.update_many = AsyncMock()
        mock_created_line = SimpleNamespace(id="ql_email_2")
        mock_tx.quotelineitem.create = AsyncMock(return_value=mock_created_line)
        mock_tx.orderitem.update = AsyncMock()
        mock_tx.activitylog.create = AsyncMock()

        mock_send_email = AsyncMock(side_effect=RuntimeError("SMTP transport error"))
        mock_support_identity = AsyncMock(return_value=("support@fracktal.in", "Fracktal Works", "support@fracktal.in"))

        with patch("app.services.email.send_email_async", mock_send_email), \
             patch("app.services.email_identity.support_identity", mock_support_identity):
            result = await send_order_quote(
                order_id="ord_email_2",
                current_user={"id": "staff_1", "email": "staff@fracktal.in", "role": "admin"}
            )

        self.assertTrue(result["success"])
        self.assertEqual(result["reviewStage"], "quote_sent")

    @patch("app.api.routes.customer.db.order")
    async def test_send_order_quote_unpriced_raises_400(self, mock_order):
        item1 = DummyItem(id="item_1", orderId="ord_1", quantity=1, unitPrice=0.0, totalPrice=0.0, fileName="unpriced.stl")
        order = DummyOrder(id="ord_1", items=[item1])
        order.orderNumber = "FW-TEST2"
        mock_order.find_unique = AsyncMock(return_value=order)

        with self.assertRaises(HTTPException) as ctx:
            await send_order_quote(
                order_id="ord_1",
                current_user={"id": "staff_1", "role": "admin"}
            )
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("still unpriced", ctx.exception.detail)

    @patch("app.api.routes.customer.db")
    async def test_send_order_quote_refuses_a_paid_order_before_any_write(self, mock_db):
        """Paid means orders.paidAt (#503): a paid order still at 'placed' gets
        no new quote, and no transaction starts. No payment-row lookup is
        involved, so a refund-flagged capture (#489) doesn't block re-quoting."""
        from datetime import datetime, timezone
        item1 = DummyItem(id="item_1", orderId="ord_1", quantity=1, unitPrice=100.0, totalPrice=100.0)
        order = DummyOrder(id="ord_1", items=[item1])
        order.paidAt = datetime(2026, 12, 4, tzinfo=timezone.utc)
        mock_db.order.find_unique = AsyncMock(return_value=order)
        lookup = AsyncMock(return_value=True)

        with patch("app.api.routes.customer.has_succeeded_payment", lookup), \
             self.assertRaises(HTTPException) as ctx:
            await send_order_quote(order_id="ord_1", current_user={"id": "staff_1", "role": "admin"})
        self.assertEqual(ctx.exception.status_code, 409)
        mock_db.tx.assert_not_called()
        lookup.assert_not_awaited()

    @patch("app.api.routes.customer.db")
    @patch("app.api.routes.quotes._sync_order_pricing_from_quotes")
    async def test_approve_order_quote_updates_status(self, mock_sync_pricing, mock_db):
        order = DummyOrder(id="ord_1", items=[])
        order.orderNumber = "FW-TEST3"
        order.customerId = "cust_1"
        order.customer = None
        order.userId = "user_1"
        order.status = "placed"

        mock_line = SimpleNamespace(
            id="ql_1",
            status="sent",
            calculatedPrice=100.0,
            quoteGroupId="g_1",
        )

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.quotelineitem.find_many = AsyncMock(return_value=[mock_line])
        mock_db.activitylog.create = AsyncMock()

        tx_mock = MagicMock()
        tx_mock.__aenter__ = AsyncMock(return_value=tx_mock)
        tx_mock.__aexit__ = AsyncMock(return_value=None)
        tx_mock.quotelineitem = MagicMock()
        tx_mock.quotelineitem.update_many = AsyncMock(return_value=1)
        tx_mock.order.update_many = AsyncMock(return_value=1)  # the conditional claim (#487)
        tx_mock.activitylog.create = AsyncMock()
        mock_db.tx = MagicMock(return_value=tx_mock)

        result = await approve_order_quote(
            order_id="ord_1",
            current_user={"id": "user_1", "email": "customer@example.com", "role": "customer"}
        )

        self.assertTrue(result["success"])
        self.assertEqual(result["status"], "quote_approved")
        tx_mock.quotelineitem.update_many.assert_awaited_once()
        mock_sync_pricing.assert_awaited_once()
        self.assertIs(mock_sync_pricing.await_args.kwargs["client"], tx_mock)

    @patch("app.api.routes.customer.db")
    async def test_approve_order_quote_rejects_without_staff_quote(self, mock_db):
        order = DummyOrder(id="ord_1", items=[])
        order.orderNumber = "FW-TEST3"
        order.userId = "user_1"
        order.status = "placed"

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.quotelineitem.find_many = AsyncMock(return_value=[])

        with self.assertRaises(HTTPException) as ctx:
            await approve_order_quote(
                order_id="ord_1",
                current_user={"id": "user_1", "email": "customer@example.com", "role": "customer"}
            )
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("without a staff-created quote", ctx.exception.detail)

    @patch("app.api.routes.customer.db")
    async def test_approve_order_quote_guards_against_zero_subtotal_and_unpriced(self, mock_db):
        # 1. Order with only unprintable items raises 400
        unp_item = DummyItem(id="unp_1", orderId="ord_1", quantity=1, unitPrice=0.0, totalPrice=0.0, reviewReason="cannot_print", operatorNotes="too thin")
        order_unp = DummyOrder(id="ord_1", items=[unp_item], subtotal=0.0)
        mock_db.order.find_unique = AsyncMock(return_value=order_unp)
        with self.assertRaises(HTTPException) as ctx:
            await approve_order_quote(order_id="ord_1", current_user={"id": "staff_1", "role": "admin"})
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("no printable parts", ctx.exception.detail)

        # 2. Order with unpriced printable item raises 400
        unpriced_item = DummyItem(id="p_1", orderId="ord_1", quantity=1, unitPrice=0.0, totalPrice=0.0)
        order_unpriced = DummyOrder(id="ord_1", items=[unpriced_item], subtotal=0.0)
        mock_db.order.find_unique = AsyncMock(return_value=order_unpriced)
        with self.assertRaises(HTTPException) as ctx:
            await approve_order_quote(order_id="ord_1", current_user={"id": "staff_1", "role": "admin"})
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("unpriced printable part", ctx.exception.detail)

        # 3. Order with valid items but ₹0 subtotal raises 400
        zero_subtotal_order = DummyOrder(id="ord_1", items=[DummyItem(id="p_1", orderId="ord_1", quantity=1, unitPrice=0.0, totalPrice=0.0)], subtotal=0.0)
        mock_db.order.find_unique = AsyncMock(return_value=zero_subtotal_order)
        with self.assertRaises(HTTPException) as ctx:
            await approve_order_quote(order_id="ord_1", current_user={"id": "staff_1", "role": "admin"})
        self.assertEqual(ctx.exception.status_code, 400)

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.order")
    async def test_cannot_edit_price_on_paid_or_in_production_order(self, mock_order):
        for locked_status in ("paid", "in_production", "shipped"):
            item1 = DummyItem(id="item_1", orderId="ord_1", quantity=1, unitPrice=200.0, totalPrice=200.0)
            order = DummyOrder(id="ord_1", items=[item1])
            order.status = locked_status
            order.orderNumber = "FW-PAID"
            mock_order.find_unique = AsyncMock(return_value=order)

            body = OrderItemReviewUpdate(unitPrice=300.0)
            with self.assertRaises(HTTPException) as ctx:
                await update_order_item_review(order_id="ord_1", item_id="item_1", body=body)
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("Order status:", ctx.exception.detail)
            self.assertNotIn("_", ctx.exception.detail)  # a plain status name, never the raw enum

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.order")
    async def test_cannot_edit_price_when_quote_declared_to_customer(self, mock_order):
        item1 = DummyItem(id="item_1", orderId="ord_1", quantity=1, unitPrice=200.0, totalPrice=200.0)
        sent_line = SimpleNamespace(sentAt=datetime(2026, 11, 14, tzinfo=timezone.utc), status="sent")
        order = DummyOrder(id="ord_1", items=[item1])
        order.status = "placed"
        order.reviewBeforePayment = True
        order.quoteLineItems = [sent_line]
        order.orderNumber = "FW-SENT"
        mock_order.find_unique = AsyncMock(return_value=order)

        body = OrderItemReviewUpdate(unitPrice=300.0)
        with self.assertRaises(HTTPException) as ctx:
            await update_order_item_review(order_id="ord_1", item_id="item_1", body=body)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("already been declared", ctx.exception.detail)

    @patch("app.api.routes.customer.has_pending_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db")
    async def test_recall_quote_cancels_sent_quote_lines(self, mock_db):
        order = DummyOrder(id="ord_1", items=[])
        order.status = "placed"
        order.orderNumber = "FW-RECALL"
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.payment.find_many = AsyncMock(return_value=[])

        mock_tx = AsyncMock()
        mock_db.tx.return_value.__aenter__.return_value = mock_tx
        mock_tx.query_raw = AsyncMock(return_value=[])
        mock_tx.order.find_unique = AsyncMock(return_value=order)
        mock_tx.payment.update_many = AsyncMock(return_value=0)
        mock_tx.quotelineitem.update_many = AsyncMock()
        mock_tx.activitylog.create = AsyncMock()

        result = await recall_order_quote(
            order_id="ord_1",
            current_user={"id": "staff_1", "email": "staff@fracktal.in", "role": "admin"}
        )
        self.assertTrue(result["success"])
        self.assertEqual(result["reviewStage"], "needs_quote")
        mock_tx.quotelineitem.update_many.assert_called_once()

    @patch("app.api.routes.customer.has_pending_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db")
    async def test_recalling_an_accepted_quote_cancels_it_for_the_customer(self, mock_db):
        # Flow audit 2026-12-23: recall after acceptance left the lines
        # "accepted", so the customer saw "Approved" with nothing to do.
        order = DummyOrder(id="ord_2", items=[])
        order.status = "quote_approved"
        order.orderNumber = "FW-RECALL-ACC"
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.payment.find_many = AsyncMock(return_value=[])

        mock_tx = AsyncMock()
        mock_db.tx.return_value.__aenter__.return_value = mock_tx
        mock_tx.query_raw = AsyncMock(return_value=[])
        mock_tx.order.find_unique = AsyncMock(return_value=order)
        mock_tx.order.update_many = AsyncMock(return_value=1)
        mock_tx.payment.update_many = AsyncMock(return_value=0)
        mock_tx.quotelineitem.update_many = AsyncMock()
        mock_tx.activitylog.create = AsyncMock()

        result = await recall_order_quote(
            order_id="ord_2",
            current_user={"id": "staff_1", "email": "staff@fracktal.in", "role": "admin"}
        )
        self.assertEqual(result["status"], "placed")
        cancelled = mock_tx.quotelineitem.update_many.await_args.kwargs
        self.assertIn(QuoteStatus.accepted, cancelled["where"]["status"]["in"])
        self.assertEqual(cancelled["data"]["status"], QuoteStatus.cancelled)

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.order")
    async def test_cannot_recall_quote_on_paid_order(self, mock_order):
        order = DummyOrder(id="ord_1", items=[])
        order.status = "paid"
        order.orderNumber = "FW-PAID2"
        mock_order.find_unique = AsyncMock(return_value=order)

        with self.assertRaises(HTTPException) as ctx:
            await recall_order_quote(
                order_id="ord_1",
                current_user={"id": "staff_1", "role": "admin"}
            )
        self.assertEqual(ctx.exception.status_code, 409)

    @patch("app.api.routes.customer.db.order")
    async def test_send_order_quote_rejects_cancelled_or_paid_orders_with_409(self, mock_order):
        for terminal_status in ("cancelled", "paid", "in_production", "refunded"):
            order = DummyOrder(id="ord_1", items=[DummyItem(id="i1", orderId="ord_1", quantity=1, unitPrice=100.0, totalPrice=100.0)])
            order.status = terminal_status
            mock_order.find_unique = AsyncMock(return_value=order)
            with self.assertRaises(HTTPException) as ctx:
                await send_order_quote(order_id="ord_1", current_user={"id": "staff_1", "role": "admin"})
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn(terminal_status, ctx.exception.detail)



if __name__ == "__main__":
    unittest.main()

