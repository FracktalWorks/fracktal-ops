import unittest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from main import app
from app.api.routes.auth import get_current_user
from app.api.routes.customer import update_order_status, OrderStatusUpdate
from fastapi import HTTPException
from prisma import Json

_STAFF_USER = {"id": "staff-1", "role": "internal"}


def _reads(existing, updated):
    """db.order.find_unique for update_order_status: the first read (no
    include) is the order it validates against; the re-read after the
    conditional write (include=...) is the order as written."""
    async def read(*args, **kwargs):
        return updated if "include" in kwargs else existing
    return read

class DummyCustomer:
    def __init__(self, email, name):
        self.email = email
        self.name = name

class DummyItem:
    def __init__(self, id, fileName, reviewReason=None, operatorNotes=None, cannotPrint=False):
        self.id = id
        self.fileName = fileName
        self.reviewReason = reviewReason
        self.operatorNotes = operatorNotes
        self.cannotPrint = cannotPrint

class DummyOrder:
    def __init__(self, id, status, orderNumber, customer=None, items=None, notes=None):
        self.id = id
        self.status = status
        self.orderNumber = orderNumber
        self.customer = customer
        self.items = items or []
        self.notes = notes

class TestUpdateOrderStatus(unittest.IsolatedAsyncioTestCase):
    def _no_payment_by_default(self):
        # The payment lookup reads its own db handle: no payment unless a test
        # says so (an error there now stops the request instead of passing).
        p = patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
        p.start()
        self.addCleanup(p.stop)

    def setUp(self):
        self._no_payment_by_default()

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_update_order_status_sends_email_on_change(self, mock_support_identity, mock_send_email, mock_db_order):
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        
        customer = DummyCustomer(email="test@example.com", name="Test User")
        # From quality_check (rework): placed -> in_production is Send to Production's, not the menu's.
        existing_order = DummyOrder(id="ord_123", status="quality_check", orderNumber="ORD-001", customer=customer)
        updated_order = DummyOrder(id="ord_123", status="in_production", orderNumber="ORD-001", customer=customer)
        
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing_order, updated_order))
        mock_db_order.update_many = AsyncMock(return_value=1)
        
        body = OrderStatusUpdate(status="in_production")
        res = await update_order_status(order_id="ord_123", body=body, current_user=_STAFF_USER)
        
        self.assertEqual(res["message"], "Order status updated to 'in_production'")
        mock_send_email.assert_called_once()
        call_kwargs = mock_send_email.call_args[1]
        self.assertEqual(call_kwargs["to"], "test@example.com")
        self.assertIn("In production", call_kwargs["subject"])
        self.assertIn("In production", call_kwargs["body"])
        
    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    async def test_update_order_status_no_email_if_no_change(self, mock_send_email, mock_db_order):
        existing_order = DummyOrder(id="ord_123", status="placed", orderNumber="ORD-001")
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        
        body = OrderStatusUpdate(status="placed")
        res = await update_order_status(order_id="ord_123", body=body, current_user=_STAFF_USER)
        
        self.assertEqual(res["message"], "Order status is already 'placed'")
        mock_send_email.assert_not_called()
        mock_db_order.update_many.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_update_order_status_cancelled_with_unprintable_notes_sends_detailed_email(self, mock_support_identity, mock_send_email, mock_db_order):
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        customer = DummyCustomer(email="customer@example.com", name="Jane Doe")
        unprintable_item = DummyItem(
            id="item-1",
            fileName="Casing.stl",
            cannotPrint=True,
            reviewReason="cannot_print",
            operatorNotes="Wall thickness is only 0.4mm (minimum 0.8mm required)",
        )
        existing_order = DummyOrder(
            id="ord_cancelled_1",
            status="placed",
            orderNumber="FW-2026-001",
            customer=customer,
            items=[unprintable_item],
        )
        updated_order = DummyOrder(
            id="ord_cancelled_1",
            status="cancelled",
            orderNumber="FW-2026-001",
            customer=customer,
            items=[unprintable_item],
        )
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing_order, updated_order))
        mock_db_order.update_many = AsyncMock(return_value=1)

        body = OrderStatusUpdate(status="cancelled")
        res = await update_order_status(order_id="ord_cancelled_1", body=body, current_user=_STAFF_USER)

        self.assertEqual(res["message"], "Order status updated to 'cancelled'")
        mock_send_email.assert_called_once()
        call_kwargs = mock_send_email.call_args[1]
        self.assertEqual(call_kwargs["to"], "customer@example.com")
        self.assertIn("Order Cancelled", call_kwargs["subject"])
        self.assertIn("FW-2026-001", call_kwargs["subject"])
        self.assertIn("Casing.stl", call_kwargs["body"])
        self.assertIn("Wall thickness is only 0.4mm (minimum 0.8mm required)", call_kwargs["body"])
        self.assertIn("Wall Thickness", call_kwargs["body"])
        self.assertIn("Watertight Geometry", call_kwargs["body"])
        self.assertIn("/order/ord_cancelled_1", call_kwargs["body"])
        self.assertIn("support@example.com", call_kwargs["body"])
        self.assertIn("you will not be charged", call_kwargs["body"])

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_cancellation_emails_never_print_none_when_no_support_address_is_set(self, mock_support_identity, mock_send_email, mock_db_order):
        # support_identity() is (None, None, None) until an admin sets a support address.
        mock_support_identity.return_value = (None, None, None)
        customer = DummyCustomer(email="customer@example.com", name="Jane Doe")
        unprintable = DummyItem(id="item-1", fileName="Casing.stl", cannotPrint=True,
                                reviewReason="cannot_print", operatorNotes="Walls too thin")
        for items in ([unprintable], []):  # the feasibility email and the plain one
            with self.subTest(unprintable=bool(items)):
                mock_send_email.reset_mock()
                mock_db_order.find_unique = AsyncMock(side_effect=_reads(
                    DummyOrder(id="ord_c", status="placed", orderNumber="FW-C", customer=customer, items=items),
                    DummyOrder(id="ord_c", status="cancelled", orderNumber="FW-C", customer=customer, items=items),
                ))
                mock_db_order.update_many = AsyncMock(return_value=1)
                await update_order_status(order_id="ord_c", body=OrderStatusUpdate(status="cancelled"), current_user=_STAFF_USER)
                email_body = mock_send_email.call_args[1]["body"]
                self.assertNotIn("None", email_body)
                self.assertIn("reply", email_body)

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_update_order_status_cancelled_paid_order_mentions_refund(self, mock_support_identity, mock_send_email, mock_db_order):
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        customer = DummyCustomer(email="customer@example.com", name="Jane Doe")
        unprintable_item = DummyItem(
            id="item-1",
            fileName="Casing.stl",
            cannotPrint=True,
            reviewReason="cannot_print",
            operatorNotes="Wall thickness is only 0.4mm",
        )
        existing_order = DummyOrder(
            id="ord_cancelled_paid",
            status="paid",
            orderNumber="FW-2026-PAID",
            customer=customer,
            items=[unprintable_item],
        )
        updated_order = DummyOrder(
            id="ord_cancelled_paid",
            status="cancelled",
            orderNumber="FW-2026-PAID",
            customer=customer,
            items=[unprintable_item],
        )
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing_order, updated_order))
        mock_db_order.update_many = AsyncMock(return_value=1)

        body = OrderStatusUpdate(status="cancelled")
        res = await update_order_status(order_id="ord_cancelled_paid", body=body, current_user=_STAFF_USER)

        self.assertEqual(res["message"], "Order status updated to 'cancelled'")
        mock_send_email.assert_called_once()
        call_kwargs = mock_send_email.call_args[1]
        self.assertIn("full refund will be processed", call_kwargs["body"])
        self.assertNotIn("you will not be charged", call_kwargs["body"])

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_cancelled_generic_manual_review_sends_standard_cancellation(self, mock_support_identity, mock_send_email, mock_db_order):
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        customer = DummyCustomer(email="customer@example.com", name="Jane Doe")
        generic_review_item = DummyItem(
            id="item-2",
            fileName="Bracket.stl",
            reviewReason="Needs a manual review",
        )
        existing_order = DummyOrder(
            id="ord_cancelled_generic",
            status="placed",
            orderNumber="FW-2026-GEN",
            customer=customer,
            items=[generic_review_item],
        )
        updated_order = DummyOrder(
            id="ord_cancelled_generic",
            status="cancelled",
            orderNumber="FW-2026-GEN",
            customer=customer,
            items=[generic_review_item],
        )
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing_order, updated_order))
        mock_db_order.update_many = AsyncMock(return_value=1)

        body = OrderStatusUpdate(status="cancelled", note="Generic manual review cancelled")
        res = await update_order_status(order_id="ord_cancelled_generic", body=body, current_user=_STAFF_USER)

        self.assertEqual(res["message"], "Order status updated to 'cancelled'")
        mock_send_email.assert_called_once()
        call_kwargs = mock_send_email.call_args[1]
        # Must send generic cancellation email, not manufacturing feasibility email
        self.assertEqual(call_kwargs["subject"], "Order Cancelled — FW-2026-GEN")
        self.assertNotIn("Manufacturing Feasibility Review", call_kwargs["subject"])
        self.assertNotIn("How to fix your CAD model", call_kwargs["body"])

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_update_order_status_preserves_customer_checkout_notes(self, mock_support_identity, mock_send_email, mock_db_order):
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        customer = DummyCustomer(email="customer@example.com", name="Customer")
        existing_order = DummyOrder(
            id="ord_notes",
            status="placed",
            orderNumber="FW-2026-NOTES",
            customer=customer,
            notes="Please leave package at the front porch door.",
        )
        updated_order = DummyOrder(
            id="ord_notes",
            status="confirmed",
            orderNumber="FW-2026-NOTES",
            customer=customer,
            notes="Please leave package at the front porch door.",
        )
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing_order, updated_order))
        mock_db_order.update_many = AsyncMock(return_value=1)

        body = OrderStatusUpdate(status="confirmed", note="Staff internal transition note")
        await update_order_status(order_id="ord_notes", body=body, current_user=_STAFF_USER)

        # Verify update call data does NOT write note into Order.notes
        update_data = mock_db_order.update_many.call_args[1]["data"]
        self.assertNotIn("notes", update_data)

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_update_order_status_cancelled_without_unprintable_notes(self, mock_support_identity, mock_send_email, mock_db_order):
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        customer = DummyCustomer(email="customer@example.com", name="John Smith")
        existing_order = DummyOrder(
            id="ord_cancelled_2",
            status="placed",
            orderNumber="FW-2026-002",
            customer=customer,
            items=[],
            notes="Customer called to cancel.",
        )
        updated_order = DummyOrder(
            id="ord_cancelled_2",
            status="cancelled",
            orderNumber="FW-2026-002",
            customer=customer,
            items=[],
            notes="Customer called to cancel.",
        )
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing_order, updated_order))
        mock_db_order.update_many = AsyncMock(return_value=1)

        body = OrderStatusUpdate(status="cancelled", note="Customer called to cancel.")
        res = await update_order_status(order_id="ord_cancelled_2", body=body, current_user=_STAFF_USER)

        self.assertEqual(res["message"], "Order status updated to 'cancelled'")
        mock_send_email.assert_called_once()
        call_kwargs = mock_send_email.call_args[1]
        self.assertEqual(call_kwargs["to"], "customer@example.com")
        self.assertIn("Order Cancelled", call_kwargs["subject"])
        self.assertIn("FW-2026-002", call_kwargs["subject"])
        self.assertIn("Customer called to cancel.", call_kwargs["body"])
        self.assertIn("/order/ord_cancelled_2", call_kwargs["body"])

class TestOrderTransitions(unittest.IsolatedAsyncioTestCase):
    """#377: the API enforces the order lifecycle."""

    def test_a_pickup_order_goes_from_ready_straight_to_delivered(self):
        # Audit 2026-12-23: pickup orders had to be marked "shipped" first,
        # and the customer was told their collect-in-person order shipped.
        from app.services.workflow_service import allowed_next_order_statuses
        self.assertIn("delivered", allowed_next_order_statuses("ready", pickup=True))
        self.assertNotIn("delivered", allowed_next_order_statuses("ready"))
        self.assertIn("shipped", allowed_next_order_statuses("ready", pickup=True))
        self.assertNotIn("delivered", allowed_next_order_statuses("in_production", pickup=True))

    def test_allowed_next_statuses(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        # Never "paid": that is the webhook or a recorded payment (2026-10-23).
        # Never "in_production" before production: that is Send to Production (handoff logged).
        self.assertEqual(nxt("placed"), ["confirmed", "pending_payment", "cancelled"])
        # Unpaid review/card order: no factory before payment.
        self.assertEqual(nxt("placed", production_blocked=True), ["pending_payment", "cancelled"])
        self.assertEqual(nxt("quote_approved", production_blocked=True), ["pending_payment", "cancelled"])
        self.assertNotIn("in_production", nxt("paid"))
        self.assertEqual(nxt("delivered"), [])
        self.assertEqual(nxt("not-a-status"), [])

    @patch("app.api.routes.customer.db.order")
    async def test_an_invalid_move_is_refused(self, mock_db_order):
        existing = DummyOrder(id="ord_1", status="delivered", orderNumber="ORD-9")
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update_many = AsyncMock()
        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("This order is closed", e.exception.detail)
        mock_db_order.update_many.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    async def test_an_unpaid_review_order_cannot_go_to_production(self, mock_db_order):
        existing = DummyOrder(id="ord_2", status="placed", orderNumber="ORD-10")
        existing.reviewBeforePayment = True
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update_many = AsyncMock()
        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_2", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("Allowed next: pending_payment, cancelled", e.exception.detail)
        mock_db_order.update_many.assert_not_called()

    def test_allowed_next_statuses_blocks_production_when_production_blocked(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        self.assertEqual(nxt("placed", production_blocked=True), ["pending_payment", "cancelled"])
        self.assertEqual(nxt("quote_approved", production_blocked=True), ["pending_payment", "cancelled"])
        self.assertEqual(nxt("placed", production_blocked=False), ["confirmed", "pending_payment", "cancelled"])

    def test_a_blocked_order_at_confirmed_cannot_go_to_production_545(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        self.assertEqual(nxt("confirmed", production_blocked=True), ["cancelled", "refunded"])
        self.assertEqual(nxt("confirmed"), ["cancelled", "refunded"])

    @patch("app.api.routes.customer.db.order")
    async def test_unpaid_card_order_at_confirmed_cannot_move_to_in_production_545(self, mock_db_order):
        for method in ("card", "upi"):
            existing = DummyOrder(id="ord_c", status="confirmed", orderNumber="ORD-C")
            existing.paymentMethod = method
            existing.reviewBeforePayment = False
            existing.paidAt = None
            existing.sentToProductionAt = None
            mock_db_order.find_unique = AsyncMock(return_value=existing)
            mock_db_order.update_many = AsyncMock()
            with self.assertRaises(HTTPException) as e:
                await update_order_status(order_id="ord_c", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
            self.assertEqual(e.exception.status_code, 409)
            self.assertIn("once the payment is confirmed", e.exception.detail)
            mock_db_order.update_many.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    async def test_an_unpaid_bank_transfer_order_at_confirmed_cannot_move_to_in_production(self, mock_db_order):
        """#479 (owner decision 2026-12-12) replaced 2026-09-09: an unpaid bank
        transfer waits for its payment like any other order. The way past it
        is Record payment, or Send to Production with a reason, never the menu."""
        existing = DummyOrder(id="ord_bt", status="confirmed", orderNumber="ORD-BT", customer=DummyCustomer(email=None, name=None))
        existing.paymentMethod = "bank_transfer"
        existing.reviewBeforePayment = False
        existing.paidAt = None
        existing.sentToProductionAt = None
        existing.deliveryMethod = "pickup"
        existing.trackingNumber = None
        existing.deliveredAt = None
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update_many = AsyncMock()
        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_bt", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("no payment is recorded", e.exception.detail)
        mock_db_order.update_many.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    async def test_a_paid_review_order_in_placed_or_quote_approved_can_move_forward_545(self, mock_db_order):
        """Send to Production already sends it (paidAt set): the menu agrees."""
        from datetime import datetime, timezone
        for current in ("placed", "quote_approved"):
            existing = DummyOrder(id="ord_r", status=current, orderNumber="ORD-R", customer=DummyCustomer(email=None, name=None))
            existing.paymentMethod = "card"
            existing.reviewBeforePayment = True
            existing.paidAt = datetime.now(timezone.utc)
            existing.sentToProductionAt = None
            existing.deliveryMethod = "pickup"
            existing.trackingNumber = None
            existing.deliveredAt = None
            mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing, DummyOrder(id="ord_r", status="confirmed", orderNumber="ORD-R")))
            mock_db_order.update_many = AsyncMock(return_value=1)
            with patch("app.api.routes.customer.resolve_order_customer_identity", return_value={"email": None, "name": None}):
                res = await update_order_status(order_id="ord_r", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
            self.assertEqual(res["message"], "Order status updated to 'confirmed'")

    @patch("app.api.routes.customer.db.order")
    async def test_unpaid_card_and_upi_orders_cannot_move_to_confirmed_or_in_production(self, mock_db_order):
        for method in ("card", "upi"):
            for target_status in ("confirmed", "in_production"):
                existing = DummyOrder(id="ord_gw", status="placed", orderNumber="ORD-GW")
                existing.paymentMethod = method
                existing.reviewBeforePayment = False
                mock_db_order.find_unique = AsyncMock(return_value=existing)
                mock_db_order.update_many = AsyncMock()
                with self.assertRaises(HTTPException) as e:
                    await update_order_status(order_id="ord_gw", body=OrderStatusUpdate(status=target_status), current_user=_STAFF_USER)
                self.assertEqual(e.exception.status_code, 409)
                self.assertIn(method, e.exception.detail)
                mock_db_order.update_many.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_paid_card_order_can_move_to_confirmed(
        self, mock_support_identity, mock_send_email, mock_db_order
    ):
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        customer = DummyCustomer(email="test@example.com", name="Test User")
        existing = DummyOrder(id="ord_paid", status="placed", orderNumber="ORD-PAID", customer=customer)
        existing.paymentMethod = "card"
        existing.reviewBeforePayment = False
        # Paid is orders.paidAt (#503), written with the succeeded payment.
        from datetime import datetime, timezone
        existing.paidAt = datetime(2026, 12, 3, tzinfo=timezone.utc)
        updated = DummyOrder(id="ord_paid", status="confirmed", orderNumber="ORD-PAID", customer=customer)
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing, updated))
        mock_db_order.update_many = AsyncMock(return_value=1)

        res = await update_order_status(order_id="ord_paid", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
        self.assertEqual(res["message"], "Order status updated to 'confirmed'")
        mock_db_order.update_many.assert_awaited_once()

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_an_order_already_sent_to_production_is_not_payment_gated_like_the_menu(
        self, mock_support_identity, mock_send_email, mock_db_order
    ):
        # get_order's menu skips the payment gate once sentToProductionAt is set;
        # PATCH .../status must give the same answer.
        from datetime import datetime, timezone
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        customer = DummyCustomer(email="test@example.com", name="Test User")
        existing = DummyOrder(id="ord_sent", status="placed", orderNumber="ORD-SENT", customer=customer)
        existing.paymentMethod = "card"
        existing.reviewBeforePayment = False
        existing.sentToProductionAt = datetime(2026, 12, 3, tzinfo=timezone.utc)
        updated = DummyOrder(id="ord_sent", status="confirmed", orderNumber="ORD-SENT", customer=customer)
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing, updated))
        mock_db_order.update_many = AsyncMock(return_value=1)

        res = await update_order_status(order_id="ord_sent", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
        self.assertEqual(res["message"], "Order status updated to 'confirmed'")

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_bank_transfer_order_moves_to_confirmed_only_once_paid(
        self, mock_support_identity, mock_send_email, mock_db_order
    ):
        """#479 (2026-12-12): unpaid, the move is refused; with a recorded
        payment (paidAt), it goes as before."""
        from datetime import datetime, timezone
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        customer = DummyCustomer(email="test@example.com", name="Test User")
        existing = DummyOrder(id="ord_bt", status="placed", orderNumber="ORD-BT", customer=customer)
        existing.paymentMethod = "bank_transfer"
        existing.reviewBeforePayment = False
        existing.paidAt = None
        existing.sentToProductionAt = None
        updated = DummyOrder(id="ord_bt", status="confirmed", orderNumber="ORD-BT", customer=customer)
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing, updated))
        mock_db_order.update_many = AsyncMock(return_value=1)

        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_bt", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("no payment is recorded", e.exception.detail)
        mock_db_order.update_many.assert_not_called()

        existing.paidAt = datetime(2026, 12, 11, tzinfo=timezone.utc)
        res = await update_order_status(order_id="ord_bt", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
        self.assertEqual(res["message"], "Order status updated to 'confirmed'")
        mock_db_order.update_many.assert_awaited_once()

    async def test_get_order_allowed_next_statuses_excludes_production_for_unpaid_card_order(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from app.api.routes.customer import get_order

        def make_order(status="placed", payment_method="card", paid_at=None):
            fields = dict(
                id="ord_get_1",
                paidAt=paid_at,
                orderNumber="ORD-GET-1",
                status=status,
                paymentMethod=payment_method,
                reviewBeforePayment=False,
                sentToProductionAt=None,
                userId="u1",
                customerId="c1",
                customer=None,
                items=[],
                quoteLineItems=[],
                deliveryMethod="pickup",
                deliveryCost=0,
                subtotal=100,
                taxAmount=18,
                totalAmount=118,
                totalAmountPaise=11800,
                estimatedDays=3,
                placedAt=None,
                updatedAt=None,
                billingName="Test",
                billingCompany=None,
                contactEmail="t@example.com",
                contactPhone=None,
                shippingAddressJson=None,
                notes=None,
                trackingNumber=None,
                projectName=None,
            )
            return SimpleNamespace(**fields, model_dump=lambda: dict(fields))

        staff = {"id": "staff-1", "role": "internal", "email": "s@fracktal.in"}
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=make_order())
        mock_db.activitylog.find_first = AsyncMock(return_value=None)

        with patch("app.api.routes.customer.db", mock_db), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res_unpaid = await get_order("ord_get_1", current_user=staff)
            self.assertNotIn("confirmed", res_unpaid["allowedNextStatuses"])
            self.assertNotIn("in_production", res_unpaid["allowedNextStatuses"])
            self.assertEqual(res_unpaid["allowedNextStatuses"], ["pending_payment", "cancelled"])

        from datetime import datetime, timezone
        mock_db.order.find_unique = AsyncMock(
            return_value=make_order(paid_at=datetime(2026, 12, 3, tzinfo=timezone.utc))
        )
        with patch("app.api.routes.customer.db", mock_db), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res_paid = await get_order("ord_get_1", current_user=staff)
            self.assertIn("confirmed", res_paid["allowedNextStatuses"])
            # Paid, it may be confirmed; it enters production only through Send to Production.
            self.assertNotIn("in_production", res_paid["allowedNextStatuses"])


if __name__ == "__main__":
    unittest.main()


class TestShippingNeedsTracking(unittest.IsolatedAsyncioTestCase):
    """#320: a delivery order is shipped with its courier tracking number,
    which staff give with the status change (2026-10-27)."""

    def _order(self, delivery="standard", tracking=None):
        o = DummyOrder(id="ord_1", status="ready", orderNumber="ORD-1",
                       customer=DummyCustomer(email="a@example.com", name="A"))
        o.deliveryMethod, o.trackingNumber, o.deliveredAt, o.customerId = delivery, tracking, None, "c1"
        return o

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async", new_callable=AsyncMock)
    async def test_shipped_with_a_tracking_number_saves_it(self, _send, db_order):
        db_order.find_unique = AsyncMock(side_effect=_reads(self._order(), self._order()))
        db_order.update_many = AsyncMock(return_value=1)
        await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped", trackingNumber=" DTDC123 "), current_user=_STAFF_USER)
        self.assertEqual(db_order.update_many.await_args.kwargs["data"]["trackingNumber"], "DTDC123")

    @patch("app.api.routes.customer.db.order")
    async def test_shipped_without_one_is_refused(self, db_order):
        db_order.find_unique = AsyncMock(return_value=self._order())
        db_order.update_many = AsyncMock()
        with self.assertRaises(HTTPException) as ctx:
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped"), current_user=_STAFF_USER)
        self.assertEqual(ctx.exception.status_code, 400)
        db_order.update_many.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async", new_callable=AsyncMock)
    async def test_pickup_needs_none(self, _send, db_order):
        db_order.find_unique = AsyncMock(side_effect=_reads(self._order(delivery="pickup"), self._order(delivery="pickup")))
        db_order.update_many = AsyncMock(return_value=1)
        await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped"), current_user=_STAFF_USER)
        db_order.update_many.assert_awaited_once()


class TestStatusEmailUsesTheOrderCopy(unittest.IsolatedAsyncioTestCase):
    """#448: the status email goes to the contact saved on the order, not
    whatever the customer profile says today (2026-10-27 review of #453)."""

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async", new_callable=AsyncMock)
    @patch("app.services.email_identity.support_identity", new_callable=AsyncMock)
    async def test_status_email_greets_the_name_on_the_order(self, identity, send, db_order):
        identity.return_value = ("s@example.com", "Support", "s@example.com")
        existing = DummyOrder(id="o1", status="placed", orderNumber="ORD-9",
                              customer=DummyCustomer(email="asha@example.com", name="Renamed Later"))
        updated = DummyOrder(id="o1", status="confirmed", orderNumber="ORD-9", customer=existing.customer)
        updated.billingName, updated.contactEmail = "Asha Rao", "asha@example.com"
        db_order.find_unique = AsyncMock(side_effect=_reads(existing, updated))
        db_order.update_many = AsyncMock(return_value=1)
        await update_order_status(order_id="o1", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
        kw = send.call_args.kwargs
        self.assertEqual(kw["to"], "asha@example.com")
        self.assertIn("Hi Asha Rao,", kw["body"])


class TestOrderStatusActivityLogActor(unittest.IsolatedAsyncioTestCase):
    """#537: status_updated ActivityLog records the authenticated staff/admin actor."""

    def setUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_activity_log_records_staff_and_admin_actor_id(self):
        for role, actor_id in [("internal", "staff-internal-1"), ("admin", "staff-admin-1")]:
            with self.subTest(role=role):
                customer = DummyCustomer(email="cust@example.com", name="Cust")
                existing = DummyOrder(id="ord_537", status="ready", orderNumber="ORD-537", customer=customer)
                existing.deliveryMethod, existing.trackingNumber, existing.deliveredAt, existing.customerId = "standard", None, None, "cust-1"
                updated = DummyOrder(id="ord_537", status="shipped", orderNumber="ORD-537", customer=customer)

                with (
                    patch("app.api.routes.customer.db") as mock_db,
                    patch("app.services.email.send_email_async", new_callable=AsyncMock),
                    patch("app.services.email_identity.support_identity", new_callable=AsyncMock, return_value=("s@example.com", "Support", "s@example.com")),
                ):
                    mock_db.order.find_unique = AsyncMock(side_effect=_reads(existing, updated))
                    mock_db.order.update_many = AsyncMock(return_value=1)
                    mock_db.activitylog.create = AsyncMock()

                    app.dependency_overrides[get_current_user] = lambda r=role, uid=actor_id: {"id": uid, "role": r}
                    try:
                        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                            res = await client.patch(
                                "/api/customers/orders/ord_537/status",
                                json={
                                    "status": "shipped",
                                    "trackingNumber": " DTDC537 ",
                                    "note": " Dispatched via DTDC ",
                                },
                            )
                    finally:
                        app.dependency_overrides.clear()

                self.assertEqual(res.status_code, 200, res.text)
                mock_db.activitylog.create.assert_awaited_once()
                data = mock_db.activitylog.create.await_args.kwargs["data"]
                self.assertEqual(data["orderId"], "ord_537")
                self.assertEqual(data["action"], "status_updated")
                self.assertEqual(data["userId"], actor_id)
                self.assertIsInstance(data["details"], Json)
                self.assertEqual(
                    data["details"].data,
                    {
                        "newStatus": "shipped",
                        "oldStatus": "ready",
                        "note": "Dispatched via DTDC",
                        "trackingNumber": "DTDC537",
                    },
                )

    async def test_non_staff_role_and_unauthenticated_are_rejected(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            unauth_res = await client.patch(
                "/api/customers/orders/ord_537/status",
                json={"status": "in_production"},
            )
            self.assertEqual(unauth_res.status_code, 401)

            app.dependency_overrides[get_current_user] = lambda: {"id": "cust-user-1", "role": "customer"}
            try:
                forbidden_res = await client.patch(
                    "/api/customers/orders/ord_537/status",
                    json={"status": "in_production"},
                )
            finally:
                app.dependency_overrides.clear()
            self.assertEqual(forbidden_res.status_code, 403)


class TestStatusChangeRaces(unittest.IsolatedAsyncioTestCase):
    """A status change is written only if the order is still in the status it
    was validated against: a payment or a Send to Production committed in
    between is never overwritten (a cancel from a stale read used to leave
    a cancelled order holding paidAt and a succeeded payment)."""

    def setUp(self):
        p = patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
        p.start()
        self.addCleanup(p.stop)

    def _db(self, existing, updated, changed):
        from unittest.mock import MagicMock
        db = MagicMock()
        db.order.find_unique = AsyncMock(side_effect=_reads(existing, updated))
        db.order.update_many = AsyncMock(return_value=changed)
        db.order.update = AsyncMock(return_value=updated)
        db.activitylog.create = AsyncMock()
        return db

    @patch("app.services.email.send_email_async", new_callable=AsyncMock)
    @patch("app.services.email_identity.support_identity", new_callable=AsyncMock)
    async def test_a_cancel_from_a_stale_read_does_not_overwrite_a_payment(self, identity, send):
        identity.return_value = ("s@example.com", "Support", "s@example.com")
        customer = DummyCustomer(email="c@example.com", name="C")
        # Staff read it as placed; a payment moved it to paid before the write.
        existing = DummyOrder(id="ord_r", status="placed", orderNumber="ORD-R", customer=customer)
        paid_meanwhile = DummyOrder(id="ord_r", status="paid", orderNumber="ORD-R", customer=customer)
        db = self._db(existing, paid_meanwhile, changed=0)
        with patch("app.api.routes.customer.db", db):
            with self.assertRaises(HTTPException) as e:
                await update_order_status(order_id="ord_r", body=OrderStatusUpdate(status="cancelled"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("changed while you were editing", e.exception.detail)
        db.order.update.assert_not_called()
        self.assertEqual(db.order.update_many.await_args.kwargs["where"], {"id": "ord_r", "status": "placed"})
        db.activitylog.create.assert_not_called()
        send.assert_not_called()

    @patch("app.services.email.send_email_async", new_callable=AsyncMock)
    @patch("app.services.email_identity.support_identity", new_callable=AsyncMock)
    async def test_an_unchanged_order_is_updated_as_before(self, identity, send):
        identity.return_value = ("s@example.com", "Support", "s@example.com")
        customer = DummyCustomer(email="c@example.com", name="C")
        existing = DummyOrder(id="ord_ok", status="placed", orderNumber="ORD-OK", customer=customer)
        cancelled = DummyOrder(id="ord_ok", status="cancelled", orderNumber="ORD-OK", customer=customer)
        db = self._db(existing, cancelled, changed=1)
        with patch("app.api.routes.customer.db", db):
            res = await update_order_status(order_id="ord_ok", body=OrderStatusUpdate(status="cancelled"), current_user=_STAFF_USER)
        self.assertEqual(res, {"message": "Order status updated to 'cancelled'", "order": cancelled})
        self.assertEqual(db.order.update_many.await_args.kwargs,
                         {"where": {"id": "ord_ok", "status": "placed"}, "data": {"status": "cancelled"}})
        # The re-read has the include the old update() returned.
        self.assertEqual(db.order.find_unique.await_args.kwargs,
                         {"where": {"id": "ord_ok"}, "include": {"customer": True, "items": True}})
        db.activitylog.create.assert_awaited_once()
        send.assert_awaited_once()


class TestInProductionOnlyViaSendToProduction(unittest.IsolatedAsyncioTestCase):
    """Owner decision 2026-10-24: the production handoff is Send to Production,
    and it is logged. The status menu set in_production with no
    sentToProductionAt, no handoff log and no email, and Send to Production
    then refused the order."""

    def test_the_menu_never_offers_in_production_before_production(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        for state in ("paid", "confirmed", "placed"):
            self.assertNotIn("in_production", nxt(state), state)

    def test_rework_after_quality_check_still_goes_back_to_in_production(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        self.assertIn("in_production", nxt("quality_check"))

    @patch("app.api.routes.customer.db.order")
    async def test_patching_a_paid_order_to_in_production_is_refused(self, mock_db_order):
        from datetime import datetime, timezone
        existing = DummyOrder(id="ord_p", status="paid", orderNumber="ORD-P")
        existing.paymentMethod = "card"
        existing.reviewBeforePayment = False
        existing.paidAt = datetime(2026, 12, 20, tzinfo=timezone.utc)
        existing.sentToProductionAt = None
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update = AsyncMock()
        mock_db_order.update_many = AsyncMock(return_value=1)
        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_p", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        mock_db_order.update.assert_not_called()
        mock_db_order.update_many.assert_not_called()

    # An order already sent (sentToProductionAt set) but left at an earlier
    # status: sent unpaid at pending_payment before #479 and then paid (the
    # manual payment moves it to paid), or sent at paid before #169. Send to
    # Production refuses it (already sent), so the menu must still offer
    # In production; its handoff is already recorded.

    def test_a_sent_order_at_paid_offers_in_production(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        self.assertIn("in_production", nxt("paid", sent=True))

    def test_a_sent_order_at_placed_offers_in_production(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        self.assertIn("in_production", nxt("placed", sent=True))

    def test_an_unsent_paid_order_still_does_not_offer_in_production(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        self.assertNotIn("in_production", nxt("paid", sent=False))

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async", new_callable=AsyncMock)
    @patch("app.services.email_identity.support_identity", new_callable=AsyncMock)
    async def test_patching_a_sent_paid_order_to_in_production_succeeds(self, identity, send, mock_db_order):
        from datetime import datetime, timezone
        identity.return_value = ("s@example.com", "Support", "s@example.com")
        customer = DummyCustomer(email="c@example.com", name="C")
        existing = DummyOrder(id="ord_s", status="paid", orderNumber="ORD-S", customer=customer)
        existing.paymentMethod = "bank_transfer"
        existing.reviewBeforePayment = False
        existing.paidAt = datetime(2026, 12, 20, tzinfo=timezone.utc)
        existing.sentToProductionAt = datetime(2026, 10, 1, tzinfo=timezone.utc)
        updated = DummyOrder(id="ord_s", status="in_production", orderNumber="ORD-S", customer=customer)
        mock_db_order.find_unique = AsyncMock(side_effect=_reads(existing, updated))
        mock_db_order.update_many = AsyncMock(return_value=1)
        res = await update_order_status(order_id="ord_s", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
        self.assertEqual(res["message"], "Order status updated to 'in_production'")
        self.assertEqual(mock_db_order.update_many.await_args.kwargs["where"], {"id": "ord_s", "status": "paid"})

    async def test_get_order_menu_offers_in_production_for_a_sent_paid_order(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from app.api.routes.customer import get_order

        fields = dict(
            id="ord_gs", paidAt=datetime(2026, 12, 20, tzinfo=timezone.utc), orderNumber="ORD-GS",
            status="paid", paymentMethod="bank_transfer", reviewBeforePayment=False,
            sentToProductionAt=datetime(2026, 10, 1, tzinfo=timezone.utc), userId="u1", customerId="c1",
            customer=None, items=[], quoteLineItems=[], deliveryMethod="pickup", deliveryCost=0,
            subtotal=100, taxAmount=18, totalAmount=118, totalAmountPaise=11800, estimatedDays=3,
            placedAt=None, updatedAt=None, billingName="Test", billingCompany=None,
            contactEmail="t@example.com", contactPhone=None, shippingAddressJson=None, notes=None,
            trackingNumber=None, projectName=None,
        )
        order = SimpleNamespace(**fields, model_dump=lambda: dict(fields))
        mock_db = MagicMock()
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.activitylog.find_first = AsyncMock(return_value=None)
        staff = {"id": "staff-1", "role": "internal", "email": "s@fracktal.in"}
        with patch("app.api.routes.customer.db", mock_db), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)), \
             patch("app.api.routes.customer._unpaid_production_override", AsyncMock(return_value=None)):
            res = await get_order("ord_gs", current_user=staff)
        self.assertIn("in_production", res["allowedNextStatuses"])
