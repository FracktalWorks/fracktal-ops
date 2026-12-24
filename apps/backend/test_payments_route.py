import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient, ASGITransport
from main import app
from app.api.routes.auth import get_current_user_optional

class TestPaymentsRoute(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # These cover the route with online payment ON; the paused state
        # (the default) is test_online_payments_paused.py.
        p = patch("app.services.checkout_mode.online_payments_enabled", AsyncMock(return_value=True))
        p.start()
        self.addCleanup(p.stop)

    @patch("app.api.routes.payments.db")
    async def test_create_payment_intent_rejects_already_paid_order(self, mock_db):
        mock_order = MagicMock()
        mock_order.id = "test-order-paid"
        mock_order.status = "paid"
        mock_order.userId = None  # guest order: reachable by UUID, so the status check decides
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
            
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Order is no longer pending payment.")

    @patch("app.api.routes.payments.db")
    async def test_create_payment_intent_rejects_cancelled_order(self, mock_db):
        mock_order = MagicMock()
        mock_order.id = "test-order-cancelled"
        mock_order.status = "cancelled"
        mock_order.userId = None  # guest order: reachable by UUID, so the status check decides
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
            
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Order is no longer pending payment.")

    @patch("app.api.routes.payments.db")
    async def test_create_payment_intent_rejects_refunded_order(self, mock_db):
        mock_order = MagicMock()
        mock_order.id = "test-order-refunded"
        mock_order.status = "refunded"
        mock_order.userId = None  # guest order: reachable by UUID, so the status check decides
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
            
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Order is no longer pending payment.")

    @patch("app.api.routes.payments.payments_service.create_payment_intent")
    @patch("app.api.routes.payments.db")
    async def test_create_payment_intent_succeeds_for_guest_pending_payment_order(self, mock_db, mock_create_intent):
        mock_order = MagicMock()
        mock_order.id = "test-guest-order"
        mock_order.status = "pending_payment"
        mock_order.totalAmountPaise = 150000
        mock_order.orderNumber = "FW-GUEST1"
        mock_order.userId = None
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)
        mock_create_intent.return_value = {"intent_id": "guest_intent_1"}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
            
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"intent_id": "guest_intent_1"})

    @patch("app.api.routes.payments.payments_service.create_payment_intent")
    @patch("app.api.routes.payments.db")
    async def test_create_payment_intent_succeeds_for_quote_approved_order(self, mock_db, mock_create_intent):
        mock_order = MagicMock()
        mock_order.id = "test-quote-approved-order"
        mock_order.status = "quote_approved"
        mock_order.totalAmountPaise = 250000
        mock_order.orderNumber = "FW-QUOTE1"
        mock_order.userId = None
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)
        mock_create_intent.return_value = {"intent_id": "quote_approved_intent"}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
            
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"intent_id": "quote_approved_intent"})

    @patch("app.api.routes.payments.db")
    async def test_create_payment_intent_rejects_unauthorized_user(self, mock_db):
        mock_order = MagicMock()
        mock_order.id = "test-user-order"
        mock_order.status = "pending_payment"
        mock_order.userId = "user-alice"
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        app.dependency_overrides[get_current_user_optional] = lambda: {"id": "user-bob", "role": "customer"}
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
                
            self.assertEqual(response.status_code, 403)
            self.assertIn("do not have permission", response.json()["detail"])
        finally:
            app.dependency_overrides.pop(get_current_user_optional, None)

    @patch("app.api.routes.payments.db")
    async def test_non_owner_gets_403_not_409_for_someone_elses_paid_order(self, mock_db):
        # The status check must come after the ownership check, or a 409
        # tells a stranger that another user's order exists and is paid.
        mock_order = MagicMock()
        mock_order.id = "alice-paid-order"
        mock_order.status = "paid"
        mock_order.userId = "user-alice"
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        app.dependency_overrides[get_current_user_optional] = lambda: {"id": "user-bob", "role": "customer"}
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
            self.assertEqual(response.status_code, 403)
        finally:
            app.dependency_overrides.pop(get_current_user_optional, None)

    @patch("app.api.routes.payments.payments_service.create_payment_intent")
    @patch("app.api.routes.payments.db")
    async def test_create_payment_intent_allows_authorized_owner(self, mock_db, mock_create_intent):
        mock_order = MagicMock()
        mock_order.id = "test-user-order-2"
        mock_order.status = "pending_payment"
        mock_order.userId = "user-alice"
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)
        mock_create_intent.return_value = {"intent_id": "alice_intent"}

        app.dependency_overrides[get_current_user_optional] = lambda: {"id": "user-alice", "role": "customer"}
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
                
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"intent_id": "alice_intent"})
        finally:
            app.dependency_overrides.pop(get_current_user_optional, None)

    @patch("app.api.routes.payments.payments_service.create_payment_intent")
    @patch("app.api.routes.payments.db")
    async def test_create_payment_intent_allows_staff_user(self, mock_db, mock_create_intent):
        mock_order = MagicMock()
        mock_order.id = "test-user-order-3"
        mock_order.status = "pending_payment"
        mock_order.userId = "user-alice"
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)
        mock_create_intent.return_value = {"intent_id": "staff_intent"}

        app.dependency_overrides[get_current_user_optional] = lambda: {"id": "staff-admin", "role": "admin"}
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(f"/api/orders/{mock_order.id}/payment-intent")
                
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"intent_id": "staff_intent"})
        finally:
            app.dependency_overrides.pop(get_current_user_optional, None)
