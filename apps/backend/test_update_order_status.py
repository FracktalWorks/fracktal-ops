import unittest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from main import app
from app.api.routes.auth import get_current_user
from app.api.routes.customer import update_order_status, OrderStatusUpdate
from fastapi import HTTPException
import contextlib
from unittest.mock import MagicMock
from prisma import Json

_STAFF_USER = {"id": "staff-1", "role": "internal"}


@contextlib.contextmanager
def status_change_tx(db_order, publish=None, log_error=None):
    """The status change runs in db.tx() with its notification event (#307):
    point the transaction at the same mocked db.order, and catch the event.
    The audit row is written in the same transaction (log_error makes it fail)."""
    tx = MagicMock()
    tx.order = db_order
    tx.activitylog.create = AsyncMock(side_effect=log_error)
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=tx)
    cm.__aexit__ = AsyncMock(return_value=False)
    fake_db = MagicMock()
    fake_db.order = db_order
    fake_db.tx.return_value = cm
    with patch("app.api.routes.customer.db", fake_db):
        if publish is not None:
            yield publish
        else:
            with patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock) as pub:
                yield pub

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
    @patch("app.api.routes.customer.db.order")
    @patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock)
    async def test_a_failed_audit_row_stops_the_status_change(self, mock_publish_event, mock_db_order):
        # #466 review: the audit row is part of the status change's
        # transaction. In Postgres a failed insert aborts the transaction, so
        # carrying on as if it were optional only hid the failure.
        customer = DummyCustomer(email="test@example.com", name="Test User")
        existing_order = DummyOrder(id="ord_9", status="placed", orderNumber="ORD-009", customer=customer)
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=DummyOrder(
            id="ord_9", status="in_production", orderNumber="ORD-009", customer=customer))
        with status_change_tx(mock_db_order, mock_publish_event, log_error=RuntimeError("insert failed")):
            with self.assertRaises(HTTPException) as e:
                await update_order_status(order_id="ord_9", body=OrderStatusUpdate(status="in_production"),
                                          current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 500)
        mock_publish_event.assert_not_called()

    def _no_payment_by_default(self):
        # The payment lookup reads its own db handle: no payment unless a test
        # says so (an error there now stops the request instead of passing).
        p = patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
        p.start()
        self.addCleanup(p.stop)

    def setUp(self):
        self._no_payment_by_default()

    @patch("app.api.routes.customer.db.order")
    @patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock)
    async def test_update_order_status_sends_email_on_change(self, mock_publish_event, mock_db_order):
        customer = DummyCustomer(email="test@example.com", name="Test User")
        existing_order = DummyOrder(id="ord_123", status="placed", orderNumber="ORD-001", customer=customer)
        updated_order = DummyOrder(id="ord_123", status="in_production", orderNumber="ORD-001", customer=customer)
        
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)
        
        body = OrderStatusUpdate(status="in_production")
        with status_change_tx(mock_db_order, mock_publish_event):
            res = await update_order_status(order_id="ord_123", body=body, current_user=_STAFF_USER)
        
        self.assertEqual(res["message"], "Order status updated to 'in_production'")
        mock_publish_event.assert_called_once()
        call_kwargs = mock_publish_event.call_args[1]
        self.assertEqual(call_kwargs["order_id"], "ord_123")
        self.assertEqual(call_kwargs["payload"]["newStatus"], "in_production")
        self.assertIsNotNone(call_kwargs["transaction"], "the event commits with the status change")
        
    @patch("app.api.routes.customer.db.order")
    @patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock)
    async def test_update_order_status_no_email_if_no_change(self, mock_publish_event, mock_db_order):
        existing_order = DummyOrder(id="ord_123", status="placed", orderNumber="ORD-001")
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        
        body = OrderStatusUpdate(status="placed")
        res = await update_order_status(order_id="ord_123", body=body, current_user=_STAFF_USER)
        
        self.assertEqual(res["message"], "Order status is already 'placed'")
        mock_publish_event.assert_not_called()
        mock_db_order.update.assert_not_called()

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.order")
    @patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock)
    async def test_update_order_status_cancelled_with_unprintable_notes_sends_detailed_email(self, mock_publish_event, mock_db_order):
        from app.services.notifications.recipients import ResolvedRecipient
        from app.services.notifications.templates import render_notification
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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

        body = OrderStatusUpdate(status="cancelled")
        with status_change_tx(mock_db_order, mock_publish_event):
            res = await update_order_status(order_id="ord_cancelled_1", body=body, current_user=_STAFF_USER)

        self.assertEqual(res["message"], "Order status updated to 'cancelled'")
        mock_publish_event.assert_called_once()
        call_kwargs = mock_publish_event.call_args[1]
        rendered = render_notification(
            call_kwargs["event_type"],
            call_kwargs["payload"],
            ResolvedRecipient(user_id=None, email="customer@example.com", name="Jane Doe"),
        )
        self.assertIn("Order Cancelled", rendered["subject"])
        self.assertIn("FW-2026-001", rendered["subject"])
        self.assertIn("Casing.stl", rendered["body"])
        self.assertIn("Wall thickness is only 0.4mm (minimum 0.8mm required)", rendered["body"])
        self.assertIn("Wall Thickness", rendered["body"])
        self.assertIn("Watertight Geometry", rendered["body"])
        self.assertIn("/order/ord_cancelled_1", rendered["body"])
        self.assertIn("you will not be charged", rendered["body"])

    @patch("app.api.routes.customer.db.order")
    @patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock)
    async def test_update_order_status_cancelled_paid_order_mentions_refund(self, mock_publish_event, mock_db_order):
        from app.services.notifications.recipients import ResolvedRecipient
        from app.services.notifications.templates import render_notification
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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

        body = OrderStatusUpdate(status="cancelled")
        with status_change_tx(mock_db_order, mock_publish_event):
            res = await update_order_status(order_id="ord_cancelled_paid", body=body, current_user=_STAFF_USER)

        self.assertEqual(res["message"], "Order status updated to 'cancelled'")
        mock_publish_event.assert_called_once()
        call_kwargs = mock_publish_event.call_args[1]
        rendered = render_notification(
            call_kwargs["event_type"],
            call_kwargs["payload"],
            ResolvedRecipient(user_id=None, email="customer@example.com", name="Jane Doe"),
        )
        self.assertIn("full refund will be processed", rendered["body"])
        self.assertNotIn("you will not be charged", rendered["body"])

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.order")
    @patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock)
    async def test_cancelled_generic_manual_review_sends_standard_cancellation(self, mock_publish_event, mock_db_order):
        from app.services.notifications.recipients import ResolvedRecipient
        from app.services.notifications.templates import render_notification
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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

        body = OrderStatusUpdate(status="cancelled", note="Generic manual review cancelled")
        with status_change_tx(mock_db_order, mock_publish_event):
            res = await update_order_status(order_id="ord_cancelled_generic", body=body, current_user=_STAFF_USER)

        self.assertEqual(res["message"], "Order status updated to 'cancelled'")
        mock_publish_event.assert_called_once()
        call_kwargs = mock_publish_event.call_args[1]
        rendered = render_notification(
            call_kwargs["event_type"],
            call_kwargs["payload"],
            ResolvedRecipient(user_id=None, email="customer@example.com", name="Jane Doe"),
        )
        self.assertEqual(rendered["subject"], "Order Cancelled — FW-2026-GEN")
        self.assertNotIn("Manufacturing Feasibility Review", rendered["subject"])
        self.assertNotIn("How to fix your CAD model", rendered["body"])

    @patch("app.api.routes.customer.db.order")
    @patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock)
    async def test_update_order_status_preserves_customer_checkout_notes(self, mock_publish_event, mock_db_order):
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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

        body = OrderStatusUpdate(status="confirmed", note="Staff internal transition note")
        with status_change_tx(mock_db_order, mock_publish_event):
            await update_order_status(order_id="ord_notes", body=body, current_user=_STAFF_USER)

        # Verify update call data does NOT write note into Order.notes
        update_data = mock_db_order.update.call_args[1]["data"]
        self.assertNotIn("notes", update_data)

    @patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
    @patch("app.api.routes.customer.db.order")
    @patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock)
    async def test_update_order_status_cancelled_without_unprintable_notes(self, mock_publish_event, mock_db_order):
        from app.services.notifications.recipients import ResolvedRecipient
        from app.services.notifications.templates import render_notification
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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

        body = OrderStatusUpdate(status="cancelled", note="Customer called to cancel.")
        with status_change_tx(mock_db_order, mock_publish_event):
            res = await update_order_status(order_id="ord_cancelled_2", body=body, current_user=_STAFF_USER)

        self.assertEqual(res["message"], "Order status updated to 'cancelled'")
        mock_publish_event.assert_called_once()
        call_kwargs = mock_publish_event.call_args[1]
        rendered = render_notification(
            call_kwargs["event_type"],
            call_kwargs["payload"],
            ResolvedRecipient(user_id=None, email="customer@example.com", name="John Smith"),
        )
        self.assertIn("Order Cancelled", rendered["subject"])
        self.assertIn("FW-2026-002", rendered["subject"])
        self.assertIn("Customer called to cancel.", rendered["body"])
        self.assertIn("/order/ord_cancelled_2", rendered["body"])

class TestOrderTransitions(unittest.IsolatedAsyncioTestCase):
    """#377: the API enforces the order lifecycle."""

    def test_allowed_next_statuses(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        # Never "paid": that is the webhook or a recorded payment (2026-10-23).
        self.assertEqual(nxt("placed"), ["confirmed", "in_production", "pending_payment", "cancelled"])
        # Unpaid review/card order: no factory before payment.
        self.assertEqual(nxt("placed", production_blocked=True), ["pending_payment", "cancelled"])
        self.assertEqual(nxt("quote_approved", production_blocked=True), ["pending_payment", "cancelled"])
        self.assertIn("in_production", nxt("paid"))
        self.assertEqual(nxt("delivered"), [])
        self.assertEqual(nxt("not-a-status"), [])

    @patch("app.api.routes.customer.db.order")
    async def test_an_invalid_move_is_refused(self, mock_db_order):
        existing = DummyOrder(id="ord_1", status="delivered", orderNumber="ORD-9")
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update = AsyncMock()
        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("This order is closed", e.exception.detail)
        mock_db_order.update.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    async def test_an_unpaid_review_order_cannot_go_to_production(self, mock_db_order):
        existing = DummyOrder(id="ord_2", status="placed", orderNumber="ORD-10")
        existing.reviewBeforePayment = True
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update = AsyncMock()
        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_2", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("Allowed next: pending_payment, cancelled", e.exception.detail)
        mock_db_order.update.assert_not_called()

    def test_allowed_next_statuses_blocks_production_when_production_blocked(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        self.assertEqual(nxt("placed", production_blocked=True), ["pending_payment", "cancelled"])
        self.assertEqual(nxt("quote_approved", production_blocked=True), ["pending_payment", "cancelled"])
        self.assertEqual(nxt("placed", production_blocked=False), ["confirmed", "in_production", "pending_payment", "cancelled"])

    def test_a_blocked_order_at_confirmed_cannot_go_to_production_545(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        self.assertEqual(nxt("confirmed", production_blocked=True), ["cancelled", "refunded"])
        self.assertEqual(nxt("confirmed"), ["in_production", "cancelled", "refunded"])

    @patch("app.api.routes.customer.db.order")
    async def test_unpaid_card_order_at_confirmed_cannot_move_to_in_production_545(self, mock_db_order):
        for method in ("card", "upi"):
            existing = DummyOrder(id="ord_c", status="confirmed", orderNumber="ORD-C")
            existing.paymentMethod = method
            existing.reviewBeforePayment = False
            existing.paidAt = None
            existing.sentToProductionAt = None
            mock_db_order.find_unique = AsyncMock(return_value=existing)
            mock_db_order.update = AsyncMock()
            with self.assertRaises(HTTPException) as e:
                await update_order_status(order_id="ord_c", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
            self.assertEqual(e.exception.status_code, 409)
            self.assertIn("once the payment is confirmed", e.exception.detail)
            mock_db_order.update.assert_not_called()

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
        mock_db_order.update = AsyncMock()
        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_bt", body=OrderStatusUpdate(status="in_production"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("no payment is recorded", e.exception.detail)
        mock_db_order.update.assert_not_called()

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
            mock_db_order.find_unique = AsyncMock(return_value=existing)
            mock_db_order.update = AsyncMock(return_value=DummyOrder(id="ord_r", status="confirmed", orderNumber="ORD-R"))
            with status_change_tx(mock_db_order), \
                 patch("app.api.routes.customer.resolve_order_customer_identity", return_value={"email": None, "name": None}):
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
                mock_db_order.update = AsyncMock()
                with self.assertRaises(HTTPException) as e:
                    await update_order_status(order_id="ord_gw", body=OrderStatusUpdate(status=target_status), current_user=_STAFF_USER)
                self.assertEqual(e.exception.status_code, 409)
                self.assertIn(method, e.exception.detail)
                mock_db_order.update.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_paid_card_order_can_move_to_confirmed_or_in_production(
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
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update = AsyncMock(return_value=updated)

        with status_change_tx(mock_db_order):
            res = await update_order_status(order_id="ord_paid", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
        self.assertEqual(res["message"], "Order status updated to 'confirmed'")
        mock_db_order.update.assert_awaited_once()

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
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update = AsyncMock(return_value=updated)

        with status_change_tx(mock_db_order):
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
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update = AsyncMock(return_value=updated)

        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_bt", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("no payment is recorded", e.exception.detail)
        mock_db_order.update.assert_not_called()

        existing.paidAt = datetime(2026, 12, 11, tzinfo=timezone.utc)
        with status_change_tx(mock_db_order):
            res = await update_order_status(order_id="ord_bt", body=OrderStatusUpdate(status="confirmed"), current_user=_STAFF_USER)
        self.assertEqual(res["message"], "Order status updated to 'confirmed'")
        mock_db_order.update.assert_awaited_once()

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
            self.assertIn("in_production", res_paid["allowedNextStatuses"])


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
        db_order.find_unique = AsyncMock(return_value=self._order())
        db_order.update = AsyncMock(return_value=self._order())
        with status_change_tx(db_order) as publish:
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped", trackingNumber=" DTDC123 "), current_user=_STAFF_USER)
        self.assertEqual(db_order.update.await_args.kwargs["data"]["trackingNumber"], "DTDC123")
        self.assertEqual(publish.await_args.kwargs["payload"]["trackingNumber"], "DTDC123")

    @patch("app.api.routes.customer.db.order")
    async def test_shipped_without_one_is_refused(self, db_order):
        db_order.find_unique = AsyncMock(return_value=self._order())
        db_order.update = AsyncMock()
        with self.assertRaises(HTTPException) as ctx:
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped"), current_user=_STAFF_USER)
        self.assertEqual(ctx.exception.status_code, 400)
        db_order.update.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async", new_callable=AsyncMock)
    async def test_pickup_needs_none(self, _send, db_order):
        db_order.find_unique = AsyncMock(return_value=self._order(delivery="pickup"))
        db_order.update = AsyncMock(return_value=self._order(delivery="pickup"))
        with status_change_tx(db_order):
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped"), current_user=_STAFF_USER)
        db_order.update.assert_awaited_once()


class TestStatusEmailUsesTheOrderCopy(unittest.IsolatedAsyncioTestCase):
    """#448: status emails go to the contact saved on the order, not whatever
    the customer profile says today. Since #307 the worker sends them, and
    picks the recipient with resolve_order_customer_recipient."""

    @patch("app.services.notifications.recipients.db")
    async def test_status_email_greets_the_name_on_the_order(self, db):
        from app.services.notifications.recipients import resolve_order_customer_recipient
        order = DummyOrder(id="o1", status="confirmed", orderNumber="ORD-9",
                           customer=DummyCustomer(email="renamed@example.com", name="Renamed Later"))
        order.billingName, order.contactEmail, order.userId, order.user = "Asha Rao", "asha@example.com", None, None
        db.order.find_unique = AsyncMock(return_value=order)
        recipient = await resolve_order_customer_recipient("o1")
        self.assertEqual(recipient.email, "asha@example.com")
        self.assertEqual(recipient.name, "Asha Rao")

    @patch("app.services.notifications.recipients.db")
    async def test_an_order_from_before_the_copy_uses_the_customer_record(self, db):
        from app.services.notifications.recipients import resolve_order_customer_recipient
        order = DummyOrder(id="o2", status="confirmed", orderNumber="ORD-8",
                           customer=DummyCustomer(email="Old@Example.com", name="Old Customer"))
        order.billingName = order.contactEmail = order.userId = order.user = None
        db.order.find_unique = AsyncMock(return_value=order)
        recipient = await resolve_order_customer_recipient("o2")
        self.assertEqual(recipient.email, "old@example.com")
        self.assertEqual(recipient.name, "Old Customer")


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

                tx = MagicMock()
                tx.order.update = AsyncMock(return_value=updated)
                tx.activitylog.create = AsyncMock()
                cm = MagicMock()
                cm.__aenter__ = AsyncMock(return_value=tx)
                cm.__aexit__ = AsyncMock(return_value=False)

                with (
                    patch("app.api.routes.customer.db") as mock_db,
                    patch("app.api.routes.customer.publish_order_event", new_callable=AsyncMock, return_value=MagicMock(id="evt_537")),
                    patch("app.api.routes.customer.process_event", new_callable=AsyncMock),
                ):
                    mock_db.order.find_unique = AsyncMock(return_value=existing)
                    mock_db.tx.return_value = cm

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
                tx.activitylog.create.assert_awaited_once()
                data = tx.activitylog.create.await_args.kwargs["data"]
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
