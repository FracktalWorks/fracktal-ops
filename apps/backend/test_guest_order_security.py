"""
Regression test suite for Issue #478:
Guest order lookup allows unauthenticated access to PII, CAD files, and quote actions.

Verifies:
1. Anonymous access to an order without userId returns masked PII.
2. Anonymous access receives no CAD/file links and no quote actions.
3. Staff/admin access to guest orders remains unmasked.
4. Registered owners can access their own orders.
5. Registered users cannot access another customer's order (403 Forbidden).
6. Anonymous callers cannot access a registered customer's order (403 Forbidden).
7. list_orders does not expose unmasked guest-order data to anonymous or non-staff callers.
8. list_orders returns unmasked orders to staff/admin.
"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException

from app.services.guest_security import (
    mask_order_response,
    mask_name,
    mask_email,
    mask_phone,
    mask_company,
)


class TestPiiMaskingHelpers(unittest.TestCase):
    def test_mask_name(self):
        self.assertEqual(mask_name("Alice Walker"), "A*** W***")
        self.assertEqual(mask_name("Bob"), "B***")
        self.assertEqual(mask_name(""), "")
        self.assertEqual(mask_name(None), "")

    def test_mask_email(self):
        self.assertEqual(mask_email("alice.walker@example.com"), "a***@e***.com")
        self.assertEqual(mask_email("shopper@domain.org"), "s***@d***.org")
        self.assertEqual(mask_email(""), "")
        self.assertEqual(mask_email(None), "")
        self.assertEqual(mask_email("invalid-email"), "***@***.***")

    def test_mask_phone(self):
        self.assertEqual(mask_phone("+91 98765 43210"), "******3210")
        self.assertEqual(mask_phone("12345"), "******2345")
        self.assertEqual(mask_phone("123"), "******")
        self.assertEqual(mask_phone(""), "")
        self.assertEqual(mask_phone(None), "")

    def test_mask_company(self):
        self.assertEqual(mask_company("Fracktal Works Lab"), "F*** W*** L***")
        self.assertEqual(mask_company("Google"), "G***")
        self.assertEqual(mask_company(""), "")
        self.assertEqual(mask_company(None), "")

    def test_mask_order_response_scrubs_pii_cad_and_quotes(self):
        order_dict = {
            "id": "order-123",
            "userId": None,
            "billingName": "Alice Walker",
            "billingCompany": "Custom Hardware Ltd",
            "contactEmail": "alice@customhardware.com",
            "contactPhone": "+91 9876543210",
            "deliveryLine1": "Plot 42, Tech Park",
            "deliveryLine2": "Industrial Zone",
            "notes": "Please deliver via back gate",
            "specialInstructions": "Handle with care",
            "customer": {
                "name": "Alice Walker",
                "email": "alice@customhardware.com",
                "phone": "+91 9876543210",
                "company": "Custom Hardware Ltd",
                "address": "Plot 42, Tech Park",
            },
            "items": [
                {
                    "id": "item-1",
                    "folderPath": "/api/files/models/secret_bracket.stl",
                    "fileUrl": "https://storage.example.com/secret_bracket.stl",
                    "quoteLine": {
                        "folderPath": "/api/files/models/secret_bracket.stl",
                        "fileUrl": "https://storage.example.com/secret_bracket.stl",
                        "uploadedFile": {
                            "fileUrl": "https://storage.example.com/raw.stl",
                            "url": "https://storage.example.com/raw.stl",
                        },
                    },
                }
            ],
            "quoteLineItems": [
                {
                    "id": "ql-1",
                    "folderPath": "/api/files/models/secret_bracket.stl",
                    "fileUrl": "https://storage.example.com/secret_bracket.stl",
                }
            ],
            "allowedNextStatuses": ["quote_approved", "cancelled"],
            "quoteRejection": {"reasonLabel": "Price too high"},
        }

        masked = mask_order_response(order_dict)

        # Verification required flag
        self.assertTrue(masked.get("guestVerificationRequired"))

        # PII fields masked
        self.assertEqual(masked["billingName"], "A*** W***")
        self.assertEqual(masked["billingCompany"], "C*** H*** L***")
        self.assertEqual(masked["contactEmail"], "a***@c***.com")
        self.assertEqual(masked["contactPhone"], "******3210")
        self.assertEqual(masked["deliveryLine1"], "[Verified address on file]")
        self.assertIsNone(masked["deliveryLine2"])
        self.assertEqual(masked["notes"], "[Protected customer note]")
        self.assertEqual(masked["specialInstructions"], "[Protected customer instructions]")

        # Customer dict masked
        self.assertEqual(masked["customer"]["name"], "A*** W***")
        self.assertEqual(masked["customer"]["email"], "a***@c***.com")
        self.assertEqual(masked["customer"]["phone"], "******3210")
        self.assertEqual(masked["customer"]["company"], "C*** H*** L***")
        self.assertEqual(masked["customer"]["address"], "[Verified address on file]")

        # CAD paths & URLs stripped
        self.assertIsNone(masked["items"][0]["folderPath"])
        self.assertNotIn("fileUrl", masked["items"][0])
        self.assertIsNone(masked["items"][0]["quoteLine"]["folderPath"])
        self.assertNotIn("fileUrl", masked["items"][0]["quoteLine"])
        self.assertIsNone(masked["items"][0]["quoteLine"]["uploadedFile"]["fileUrl"])
        self.assertIsNone(masked["items"][0]["quoteLine"]["uploadedFile"]["url"])
        self.assertIsNone(masked["quoteLineItems"][0]["folderPath"])
        self.assertNotIn("fileUrl", masked["quoteLineItems"][0])

        # Quote actions stripped
        self.assertEqual(masked["allowedNextStatuses"], [])
        self.assertNotIn("quoteRejection", masked)


class TestGuestOrderRouteAccess(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guest_order = SimpleNamespace(
            id="guest-order-1",
            userId=None,
            orderNumber="FW-GUEST-01",
            status="placed",
            paymentMethod="razorpay",
            reviewBeforePayment=False,
            totalAmount=2500.0,
            subtotal=2000.0,
            deliveryCost=200.0,
            taxAmount=300.0,
            createdAt=None,
            updatedAt=None,
            placedAt=None,
            sentToProductionAt=None,
            customerId="cust-1",
            contactEmail="shopper@example.com",
            customer=SimpleNamespace(
                id="cust-1",
                name="Guest Shopper",
                email="shopper@example.com",
                phone="9876543210",
                company="Guest Co",
                address="123 Guest Rd",
                city="Bengaluru",
                state="Karnataka",
                pincode="560001",
                country="India",
            ),
            items=[
                SimpleNamespace(
                    id="item-1",
                    fileName="my_model.stl",
                    folderPath="/api/files/models/my_model.stl",
                    totalPrice=2000.0,
                    quantity=1,
                    quoteLine=None,
                )
            ],
            quoteLineItems=[],
            model_dump=lambda: {
                "id": "guest-order-1",
                "userId": None,
                "orderNumber": "FW-GUEST-01",
                "status": "placed",
                "totalAmount": 2500.0,
                "subtotal": 2000.0,
                "deliveryCost": 200.0,
                "taxAmount": 300.0,
                "billingName": "Guest Shopper",
                "billingCompany": "Guest Co",
                "contactEmail": "shopper@example.com",
                "contactPhone": "9876543210",
                "deliveryLine1": "123 Guest Rd",
                "notes": "Confidential design",
                "customer": {
                    "id": "cust-1",
                    "name": "Guest Shopper",
                    "email": "shopper@example.com",
                    "phone": "9876543210",
                    "company": "Guest Co",
                    "address": "123 Guest Rd",
                },
                "items": [
                    {
                        "id": "item-1",
                        "fileName": "my_model.stl",
                        "folderPath": "/api/files/models/my_model.stl",
                        "fileUrl": "/api/files/models/my_model.stl",
                        "totalPrice": 2000.0,
                        "quantity": 1,
                    }
                ],
                "quoteLineItems": [],
            },
        )

        self.registered_order = SimpleNamespace(
            id="reg-order-1",
            userId="user-owner-1",
            orderNumber="FW-REG-01",
            status="placed",
            paymentMethod="razorpay",
            reviewBeforePayment=False,
            totalAmount=3000.0,
            subtotal=2500.0,
            deliveryCost=200.0,
            taxAmount=300.0,
            createdAt=None,
            updatedAt=None,
            placedAt=None,
            sentToProductionAt=None,
            customerId="cust-reg-1",
            contactEmail="owner@example.com",
            customer=SimpleNamespace(
                id="cust-reg-1",
                name="Order Owner",
                email="owner@example.com",
                phone="9111122222",
                company="Owner Corp",
                address="456 Owner Ave",
                city="Bengaluru",
                state="Karnataka",
                pincode="560001",
                country="India",
            ),
            items=[
                SimpleNamespace(
                    id="item-reg-1",
                    fileName="owner_part.stl",
                    folderPath="/api/files/models/owner_part.stl",
                    totalPrice=2500.0,
                    quantity=1,
                    quoteLine=None,
                )
            ],
            quoteLineItems=[],
            model_dump=lambda: {
                "id": "reg-order-1",
                "userId": "user-owner-1",
                "orderNumber": "FW-REG-01",
                "status": "placed",
                "totalAmount": 3000.0,
                "subtotal": 2500.0,
                "deliveryCost": 200.0,
                "taxAmount": 300.0,
                "billingName": "Order Owner",
                "billingCompany": "Owner Corp",
                "contactEmail": "owner@example.com",
                "contactPhone": "9111122222",
                "deliveryLine1": "456 Owner Ave",
                "customer": {
                    "id": "cust-reg-1",
                    "name": "Order Owner",
                    "email": "owner@example.com",
                    "phone": "9111122222",
                    "company": "Owner Corp",
                    "address": "456 Owner Ave",
                },
                "items": [
                    {
                        "id": "item-reg-1",
                        "fileName": "owner_part.stl",
                        "folderPath": "/api/files/models/owner_part.stl",
                        "totalPrice": 2500.0,
                        "quantity": 1,
                    }
                ],
                "quoteLineItems": [],
            },
        )

    async def test_anonymous_caller_receives_masked_pii_no_cad_no_quotes(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", current_user=None)

        self.assertTrue(res.get("guestVerificationRequired"))
        self.assertEqual(res["billingName"], "G*** S***")
        self.assertEqual(res["contactEmail"], "s***@e***.com")
        self.assertEqual(res["deliveryLine1"], "[Verified address on file]")
        self.assertEqual(res["notes"], "[Protected customer note]")
        # CAD folderPath must be None and fileUrl stripped
        self.assertIsNone(res["items"][0]["folderPath"])
        self.assertNotIn("fileUrl", res["items"][0])
        # Quote action capabilities must be stripped
        self.assertEqual(res.get("allowedNextStatuses"), [])

    async def test_admin_staff_receives_unmasked_guest_order(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        staff_user = {"id": "staff-1", "role": "admin", "email": "admin@fracktal.in"}

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", current_user=staff_user)

        self.assertNotIn("guestVerificationRequired", res)
        self.assertEqual(res["billingName"], "Guest Shopper")
        self.assertEqual(res["contactEmail"], "shopper@example.com")
        self.assertEqual(res["deliveryLine1"], "123 Guest Rd")
        self.assertEqual(res["notes"], "Confidential design")
        self.assertEqual(res["items"][0]["folderPath"], "/api/files/models/my_model.stl")
        self.assertNotEqual(res.get("allowedNextStatuses"), [])

    async def test_registered_owner_can_access_own_order(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.registered_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        owner_user = {"id": "user-owner-1", "role": "customer", "email": "owner@example.com"}

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("reg-order-1", current_user=owner_user)

        self.assertEqual(res["billingName"], "Order Owner")
        self.assertEqual(res["contactEmail"], "owner@example.com")
        self.assertEqual(res["deliveryLine1"], "456 Owner Ave")
        self.assertEqual(res["items"][0]["folderPath"], "/api/files/models/owner_part.stl")

    async def test_registered_user_cannot_access_another_customers_order(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.registered_order)

        other_user = {"id": "user-intruder-2", "role": "customer", "email": "intruder@example.com"}

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.get_order("reg-order-1", current_user=other_user)
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("do not have permission", ctx.exception.detail)

    async def test_anonymous_caller_cannot_access_registered_order(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.registered_order)

        with patch.object(customer, "db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await customer.get_order("reg-order-1", current_user=None)
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("do not have permission", ctx.exception.detail)

    async def test_list_orders_masks_guest_orders_for_anonymous_callers(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.count = AsyncMock(return_value=1)
        db_mock.order.find_many = AsyncMock(return_value=[self.guest_order])
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])

        with patch.object(customer, "db", db_mock):
            res = await customer.list_orders(
                ids="00000000-0000-0000-0000-000000000001",
                current_user=None,
            )

        self.assertEqual(len(res["orders"]), 1)
        listed_order = res["orders"][0]
        self.assertEqual(listed_order["billingName"], "G*** S***")
        self.assertEqual(listed_order["contactEmail"], "s***@e***.com")
        self.assertEqual(listed_order["deliveryLine1"], "[Verified address on file]")
        self.assertIsNone(listed_order["items"][0]["folderPath"])
        self.assertEqual(listed_order.get("allowedNextStatuses"), [])

    async def test_list_orders_returns_unmasked_orders_for_staff(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.count = AsyncMock(return_value=1)
        db_mock.order.find_many = AsyncMock(return_value=[self.guest_order])
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])

        staff_user = {"id": "staff-1", "role": "admin", "email": "admin@fracktal.in"}

        with patch.object(customer, "db", db_mock):
            res = await customer.list_orders(
                current_user=staff_user,
            )

        self.assertEqual(len(res["orders"]), 1)
        listed_order = res["orders"][0]
        self.assertEqual(listed_order["billingName"], "Guest Shopper")
        self.assertEqual(listed_order["contactEmail"], "shopper@example.com")
        self.assertEqual(listed_order["deliveryLine1"], "123 Guest Rd")
        self.assertEqual(listed_order["items"][0]["folderPath"], "/api/files/models/my_model.stl")


if __name__ == "__main__":
    unittest.main()
