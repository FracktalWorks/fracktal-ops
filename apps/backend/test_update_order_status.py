import unittest
from unittest.mock import patch, AsyncMock
from app.api.routes.customer import update_order_status, OrderStatusUpdate
from fastapi import HTTPException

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
    @patch("app.services.email.send_email_async")
    @patch("app.services.email_identity.support_identity")
    async def test_update_order_status_sends_email_on_change(self, mock_support_identity, mock_send_email, mock_db_order):
        mock_support_identity.return_value = ("support@example.com", "Support", "support@example.com")
        
        customer = DummyCustomer(email="test@example.com", name="Test User")
        existing_order = DummyOrder(id="ord_123", status="placed", orderNumber="ORD-001", customer=customer)
        updated_order = DummyOrder(id="ord_123", status="in_production", orderNumber="ORD-001", customer=customer)
        
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)
        
        body = OrderStatusUpdate(status="in_production")
        res = await update_order_status(order_id="ord_123", body=body)
        
        self.assertEqual(res["message"], "Order status updated to 'in_production'")
        mock_send_email.assert_called_once()
        call_kwargs = mock_send_email.call_args[1]
        self.assertEqual(call_kwargs["to"], "test@example.com")
        self.assertIn("In Production", call_kwargs["subject"])
        self.assertIn("In Production", call_kwargs["body"])
        
    @patch("app.api.routes.customer.db.order")
    @patch("app.services.email.send_email_async")
    async def test_update_order_status_no_email_if_no_change(self, mock_send_email, mock_db_order):
        existing_order = DummyOrder(id="ord_123", status="placed", orderNumber="ORD-001")
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        
        body = OrderStatusUpdate(status="placed")
        res = await update_order_status(order_id="ord_123", body=body)
        
        self.assertEqual(res["message"], "Order status is already 'placed'")
        mock_send_email.assert_not_called()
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
