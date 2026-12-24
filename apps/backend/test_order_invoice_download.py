"""
Unit & integration tests for GET /api/customers/orders/{order_id}/invoice
Issue #493: In-app PDF order summary downloads for customers and internal staff.
"""

import os
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient

from app.api.routes.auth import create_access_token, get_current_user_optional
from main import app

CUSTOMER_OWNER = {"id": "11111111-1111-1111-1111-111111111111", "email": "owner@example.com", "role": "customer"}
CUSTOMER_OTHER = {"id": "22222222-2222-2222-2222-222222222222", "email": "other@example.com", "role": "customer"}
STAFF_INTERNAL = {"id": "33333333-3333-3333-3333-333333333333", "email": "staff@fracktal.in", "role": "internal"}
STAFF_ADMIN = {"id": "44444444-4444-4444-4444-444444444444", "email": "admin@fracktal.in", "role": "admin"}


def make_mock_order_item(fileName="bracket.stl", materialName="PLA", processName="FDM", quantity=2, unitPrice=150.0, totalPrice=300.0):
    item = MagicMock()
    item.fileName = fileName
    item.materialName = materialName
    item.processName = processName
    item.quantity = quantity
    item.unitPrice = unitPrice
    item.totalPrice = totalPrice
    return item


def make_mock_order(
    order_id="order-uuid-1",
    user_id="11111111-1111-1111-1111-111111111111",
    order_number="FW-1001",
    status="paid",
    items=None,
):
    order = MagicMock()
    order.id = order_id
    order.userId = user_id
    order.orderNumber = order_number
    order.status = status
    order.subtotal = 1000.0
    order.taxAmount = 180.0
    order.deliveryCost = 50.0
    order.totalAmount = 1230.0
    order.deliveryMethod = "standard"
    order.createdAt = datetime(2026, 11, 24, 10, 0, 0)
    order.billingName = "Alice Walker"
    order.billingCompany = "Hardware Co"
    order.contactEmail = "alice@hardware.co"
    order.contactPhone = "+91 9876543210"
    order.deliveryLine1 = "Plot 10, Tech Park"
    order.deliveryLine2 = None
    order.deliveryCity = "Bengaluru"
    order.deliveryState = "Karnataka"
    order.deliveryPincode = "560001"
    order.deliveryCountry = "India"
    order.customer = MagicMock(
        name="Alice Walker",
        email="alice@hardware.co",
        phone="+91 9876543210",
        company="Hardware Co",
        address="Plot 10, Tech Park",
    )
    order.items = items if items is not None else [
        make_mock_order_item("bracket.stl", "PLA", "FDM", 2, 150.0, 300.0),
        make_mock_order_item("housing.stl", "PETG", "FDM", 1, 700.0, 700.0),
    ]
    return order


class TestOrderInvoiceDownload(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user_optional, None)

    async def _get_invoice(self, order_id: str, user=None):
        if user is not None:
            app.dependency_overrides[get_current_user_optional] = lambda: user
        else:
            app.dependency_overrides[get_current_user_optional] = lambda: None
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.get(f"/api/customers/orders/{order_id}/invoice")

    async def test_authorized_customer_can_download_their_own_order_summary(self):
        mock_order = make_mock_order(order_id="order-1", user_id=CUSTOMER_OWNER["id"], order_number="FW-1001")
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("order-1", user=CUSTOMER_OWNER)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertIn('attachment; filename="order-summary-FW-1001.pdf"', response.headers["content-disposition"])
        self.assertTrue(response.content.startswith(b"%PDF"))
        db_mock.order.find_unique.assert_awaited_once_with(
            where={"id": "order-1"},
            include={"customer": True, "items": True, "adjustments": True},
        )

    async def test_customer_cannot_download_another_customers_order_summary(self):
        mock_order = make_mock_order(order_id="order-1", user_id=CUSTOMER_OWNER["id"])
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("order-1", user=CUSTOMER_OTHER)

        self.assertEqual(response.status_code, 403)
        self.assertIn("do not have permission", response.json()["detail"].lower())

    async def test_unauthenticated_caller_cannot_download_registered_order_summary(self):
        mock_order = make_mock_order(order_id="order-1", user_id=CUSTOMER_OWNER["id"])
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("order-1", user=None)

        self.assertEqual(response.status_code, 401)
        self.assertIn("authentication required", response.json()["detail"].lower())

    async def test_internal_staff_can_download_order_summary(self):
        mock_order = make_mock_order(order_id="order-1", user_id=CUSTOMER_OWNER["id"])
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("order-1", user=STAFF_INTERNAL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    async def test_admin_staff_can_download_order_summary(self):
        mock_order = make_mock_order(order_id="order-1", user_id=CUSTOMER_OWNER["id"])
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("order-1", user=STAFF_ADMIN)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    async def test_staff_bearer_token_from_staff_page_can_download_eligible_order(self):
        """Real Authorization: Bearer <staff JWT> flow (no dependency_overrides)."""
        mock_order = make_mock_order(order_id="order-staff-jwt", user_id=None, order_number="FW-STAFF-1", status="confirmed")
        staff_user_row = MagicMock(
            id=STAFF_INTERNAL["id"],
            email=STAFF_INTERNAL["email"],
            role="internal",
            isActive=True,
            createdAt=datetime(2026, 1, 1, 0, 0, 0),
        )
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)
        db_auth_mock = MagicMock()
        db_auth_mock.user.find_unique = AsyncMock(return_value=staff_user_row)

        staff_token = create_access_token(data={"sub": STAFF_INTERNAL["id"], "role": "internal"})
        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.auth.db", db_auth_mock):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                response = await client.get(
                    "/api/customers/orders/order-staff-jwt/invoice",
                    headers={"Authorization": f"Bearer {staff_token}"},
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertIn('attachment; filename="order-summary-FW-STAFF-1.pdf"', response.headers["content-disposition"])
        self.assertTrue(response.content.startswith(b"%PDF"))

    async def test_anonymous_caller_cannot_download_guest_order_summary(self):
        mock_order = make_mock_order(order_id="guest-order-1", user_id=None, order_number="FW-GUEST-01")
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("guest-order-1", user=None)

        self.assertEqual(response.status_code, 401)
        self.assertIn("authentication required", response.json()["detail"].lower())

    async def test_other_customer_cannot_download_guest_order_summary(self):
        mock_order = make_mock_order(order_id="guest-order-1", user_id=None, order_number="FW-GUEST-01")
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("guest-order-1", user=CUSTOMER_OTHER)

        self.assertEqual(response.status_code, 403)
        self.assertIn("do not have permission", response.json()["detail"].lower())

    async def test_ineligible_statuses_return_409(self):
        for ineligible_status in ("cancelled", "refunded", "pending_payment", "model_confirmed", "draft"):
            mock_order = make_mock_order(
                order_id=f"order-{ineligible_status}",
                user_id=CUSTOMER_OWNER["id"],
                status=ineligible_status,
            )
            db_mock = MagicMock()
            db_mock.order.find_unique = AsyncMock(return_value=mock_order)

            with patch("app.api.routes.customer.db", db_mock):
                resp_owner = await self._get_invoice(f"order-{ineligible_status}", user=CUSTOMER_OWNER)
                resp_staff = await self._get_invoice(f"order-{ineligible_status}", user=STAFF_ADMIN)

            self.assertEqual(resp_owner.status_code, 409, f"Expected 409 for owner on status={ineligible_status}")
            self.assertEqual(resp_staff.status_code, 409, f"Expected 409 for staff on status={ineligible_status}")
            self.assertIn(ineligible_status, resp_owner.json()["detail"])

    async def test_missing_order_returns_404(self):
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=None)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("nonexistent-order", user=CUSTOMER_OWNER)

        self.assertEqual(response.status_code, 404)
        self.assertIn("couldn't find this order", response.json()["detail"].lower())

    async def test_unsafe_order_number_is_sanitized_in_header(self):
        mock_order = make_mock_order(
            order_id="order-unsafe",
            user_id=CUSTOMER_OWNER["id"],
            order_number="FW/2026; rm -rf \"test\"\r\n",
        )
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock):
            response = await self._get_invoice("order-unsafe", user=CUSTOMER_OWNER)

        self.assertEqual(response.status_code, 200)
        cd = response.headers["content-disposition"]
        self.assertNotIn("\r", cd)
        self.assertNotIn("\n", cd)
        self.assertNotIn('""', cd)
        self.assertTrue(cd.startswith('attachment; filename="order-summary-'))
        self.assertTrue(cd.endswith('.pdf"'))

    async def test_pdf_generation_failure_returns_500(self):
        mock_order = make_mock_order(order_id="order-err", user_id=CUSTOMER_OWNER["id"])
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.services.invoice.generate_invoice_pdf", side_effect=RuntimeError("Font rendering broke")):
            response = await self._get_invoice("order-err", user=CUSTOMER_OWNER)

        self.assertEqual(response.status_code, 500)
        self.assertIn("failed to generate order summary", response.json()["detail"].lower())

    async def test_pdf_generation_runs_in_threadpool_with_customer_and_items_included(self):
        mock_order = make_mock_order(order_id="order-pool", user_id=CUSTOMER_OWNER["id"])
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=mock_order)

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.run_in_threadpool", new=AsyncMock(return_value=b"%PDF-1.4 ok")) as pool_mock:
            response = await self._get_invoice("order-pool", user=CUSTOMER_OWNER)

        self.assertEqual(response.status_code, 200)
        db_mock.order.find_unique.assert_awaited_once_with(
            where={"id": "order-pool"},
            include={"customer": True, "items": True, "adjustments": True},
        )
        pool_mock.assert_awaited_once()
        self.assertEqual(pool_mock.await_args.args[1], mock_order)


class OrderSummaryFilename(unittest.TestCase):
    """The download and every email attachment share one file name."""

    def test_uses_the_order_number(self):
        from types import SimpleNamespace
        from app.services.invoice import order_summary_filename

        self.assertEqual(order_summary_filename(SimpleNamespace(orderNumber="FW-1001", id="o1")), "order-summary-FW-1001.pdf")

    def test_replaces_unsafe_characters_and_falls_back(self):
        from types import SimpleNamespace
        from app.services.invoice import order_summary_filename

        self.assertEqual(order_summary_filename(SimpleNamespace(orderNumber='FW/1"2', id="o1")), "order-summary-FW_1_2.pdf")
        self.assertEqual(order_summary_filename(SimpleNamespace(orderNumber=None, id="abc-123")), "order-summary-abc-123.pdf")
        self.assertEqual(order_summary_filename(SimpleNamespace(orderNumber="///", id="o1")), "order-summary-order.pdf")


if __name__ == "__main__":
    unittest.main()
