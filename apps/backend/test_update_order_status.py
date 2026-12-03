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
        existing_order = DummyOrder(id="ord_123", status="placed", orderNumber="ORD-001", customer=customer)
        updated_order = DummyOrder(id="ord_123", status="in_production", orderNumber="ORD-001", customer=customer)
        
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)
        
        body = OrderStatusUpdate(status="in_production")
        res = await update_order_status(order_id="ord_123", body=body, current_user=_STAFF_USER)
        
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
        res = await update_order_status(order_id="ord_123", body=body, current_user=_STAFF_USER)
        
        self.assertEqual(res["message"], "Order status is already 'placed'")
        mock_send_email.assert_not_called()
        mock_db_order.update.assert_not_called()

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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

        body = OrderStatusUpdate(status="confirmed", note="Staff internal transition note")
        await update_order_status(order_id="ord_notes", body=body, current_user=_STAFF_USER)

        # Verify update call data does NOT write note into Order.notes
        update_data = mock_db_order.update.call_args[1]["data"]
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
        mock_db_order.find_unique = AsyncMock(return_value=existing_order)
        mock_db_order.update = AsyncMock(return_value=updated_order)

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
        await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped", trackingNumber=" DTDC123 "), current_user=_STAFF_USER)
        self.assertEqual(db_order.update.await_args.kwargs["data"]["trackingNumber"], "DTDC123")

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
        await update_order_status(order_id="ord_1", body=OrderStatusUpdate(status="shipped"), current_user=_STAFF_USER)
        db_order.update.assert_awaited_once()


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
        db_order.find_unique = AsyncMock(return_value=existing)
        db_order.update = AsyncMock(return_value=updated)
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
                    mock_db.order.find_unique = AsyncMock(return_value=existing)
                    mock_db.order.update = AsyncMock(return_value=updated)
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
