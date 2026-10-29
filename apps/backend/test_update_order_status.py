import unittest
from unittest.mock import patch, AsyncMock
from app.api.routes.customer import update_order_status, OrderStatusUpdate
from fastapi import HTTPException
import contextlib
from unittest.mock import MagicMock


@contextlib.contextmanager
def status_change_tx(db_order, publish=None):
    """The status change runs in db.tx() with its notification event (#307):
    point the transaction at the same mocked db.order, and catch the event."""
    tx = MagicMock()
    tx.order = db_order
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

class DummyOrder:
    def __init__(self, id, status, orderNumber, customer=None):
        self.id = id
        self.status = status
        self.orderNumber = orderNumber
        self.customer = customer

class TestUpdateOrderStatus(unittest.IsolatedAsyncioTestCase):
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
            res = await update_order_status(order_id="ord_123", body=body)
        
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
        res = await update_order_status(order_id="ord_123", body=body)
        
        self.assertEqual(res["message"], "Order status is already 'placed'")
        mock_publish_event.assert_not_called()
        mock_db_order.update.assert_not_called()

class TestOrderTransitions(unittest.IsolatedAsyncioTestCase):
    """#377: the API enforces the order lifecycle."""

    def test_allowed_next_statuses(self):
        from app.services.workflow_service import allowed_next_order_statuses as nxt
        # Never "paid": that is the webhook or a recorded payment (2026-10-23).
        self.assertEqual(nxt("placed"), ["confirmed", "in_production", "pending_payment", "cancelled"])
        # Review before payment: no factory before payment.
        self.assertEqual(nxt("placed", True), ["pending_payment", "cancelled"])
        self.assertEqual(nxt("quote_approved", True), ["pending_payment", "cancelled"])
        self.assertIn("in_production", nxt("paid", True))
        self.assertEqual(nxt("delivered"), [])
        self.assertEqual(nxt("not-a-status"), [])

    @patch("app.api.routes.customer.db.order")
    async def test_an_invalid_move_is_refused(self, mock_db_order):
        existing = DummyOrder(id="ord_1", status="delivered", orderNumber="ORD-9")
        mock_db_order.find_unique = AsyncMock(return_value=existing)
        mock_db_order.update = AsyncMock()
        with self.assertRaises(HTTPException) as e:
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="in_production"))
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
            await update_order_status(order_id="ord_2", body=OrderStatusUpdate(status="in_production"))
        self.assertEqual(e.exception.status_code, 409)
        self.assertIn("Allowed next: pending_payment, cancelled", e.exception.detail)
        mock_db_order.update.assert_not_called()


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
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped", trackingNumber=" DTDC123 "))
        self.assertEqual(db_order.update.await_args.kwargs["data"]["trackingNumber"], "DTDC123")
        self.assertEqual(publish.await_args.kwargs["payload"]["trackingNumber"], "DTDC123")

    @patch("app.api.routes.customer.db.order")
    async def test_shipped_without_one_is_refused(self, db_order):
        db_order.find_unique = AsyncMock(return_value=self._order())
        db_order.update = AsyncMock()
        with self.assertRaises(HTTPException) as ctx:
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped"))
        self.assertEqual(ctx.exception.status_code, 400)
        db_order.update.assert_not_called()

    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async", new_callable=AsyncMock)
    async def test_pickup_needs_none(self, _send, db_order):
        db_order.find_unique = AsyncMock(return_value=self._order(delivery="pickup"))
        db_order.update = AsyncMock(return_value=self._order(delivery="pickup"))
        with status_change_tx(db_order):
            await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped"))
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
