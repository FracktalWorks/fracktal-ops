"""
Regression test suite for Issue #478:
Guest order lookup allows unauthenticated access to PII, 3D model files, and quote actions.

Verifies:
1. Anonymous access to an order without userId returns a strict allow-list masked response.
2. Anonymous access receives no 3D model file names/links, internal notes, or quote actions.
3. Staff/admin access to guest orders remains unmasked.
4. Real guest-order owners (matching email inside account claim window) receive unmasked orders in both get_order and list_orders.
5. Accounts created after a guest order cannot claim it merely by email.
6. Registered owners can access their own orders; other users and anonymous callers get 403 Forbidden.
7. list_orders masks guest orders for anonymous or non-owner callers and returns unmasked orders to staff/owners.
"""

import os
import unittest
from datetime import datetime, timedelta, timezone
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


class _Row(SimpleNamespace):
    """A row that dict() can read, like a Prisma model."""
    def __iter__(self):
        return iter(vars(self).items())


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

    def test_mask_order_response_uses_strict_allow_list(self):
        order_dict = {
            "id": "order-123",
            "orderNumber": "FW-2026-123",
            "status": "placed",
            "createdAt": "2026-11-01T10:00:00Z",
            "updatedAt": "2026-11-01T10:05:00Z",
            "placedAt": "2026-11-01T10:00:00Z",
            "sentToProductionAt": None,
            "subtotal": 2000.0,
            "deliveryCost": 200.0,
            "taxAmount": 360.0,
            "totalAmount": 2560.0,
            "reviewStage": "needs_quote",
            "reviewedByStaff": True,
            "productionBlockedReason": "Payment not recorded yet",
            "paymentRecord": {
                "method": "bank_transfer",
                "reference": "UTR-HDFC-445566",
                "amount": 2560.0,
                "by": "Staff Member",
                "at": "2026-11-01T11:00:00Z",
            },
            "userId": None,
            "billingName": "Alice Walker",
            "billingCompany": "Custom Hardware Ltd",
            "contactEmail": "alice@customhardware.com",
            "contactPhone": "+91 9876543210",
            "deliveryLine1": "Plot 42, Tech Park",
            "deliveryLine2": "Industrial Zone",
            "deliveryCity": "Bengaluru",
            "deliveryState": "Karnataka",
            "deliveryPincode": "560001",
            "trackingNumber": "DTDC-998877",
            "notes": "Please deliver via back gate",
            "specialInstructions": "Handle with care",
            "futureStaffInternalField": "should-never-leak",
            "paymentSecretMetadata": "rzp_secret_abc",
            "customer": {
                "name": "Alice Walker",
                "email": "alice@customhardware.com",
                "phone": "+91 9876543210",
                "company": "Custom Hardware Ltd",
                "address": "Plot 42, Tech Park",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560001",
            },
            "items": [
                {
                    "id": "item-1",
                    "quantity": 2,
                    "materialName": "PLA+",
                    "unitPrice": 1000.0,
                    "totalPrice": 2000.0,
                    "fileName": "secret_bracket.stl",
                    "folderPath": "/api/files/models/secret_bracket.stl",
                    "fileUrl": "https://storage.example.com/secret_bracket.stl",
                    "extraStaffHint": "confidential",
                    "quoteLine": {
                        "folderPath": "/api/files/models/secret_bracket.stl",
                        "fileUrl": "https://storage.example.com/secret_bracket.stl",
                        "uploadedFile": {
                            "originalName": "secret_bracket.stl",
                            "fileUrl": "https://storage.example.com/raw.stl",
                            "url": "https://storage.example.com/raw.stl",
                        },
                    },
                }
            ],
            "quoteLineItems": [
                {
                    "id": "ql-1",
                    "quantity": 2,
                    "material": {"id": "mat-1", "name": "PLA+"},
                    "calculatedPrice": 1000.0,
                    "totalPrice": 2000.0,
                    "status": "sent",
                    "internalNotes": "Customer margin 45%",
                    "folderPath": "/api/files/models/secret_bracket.stl",
                    "fileUrl": "https://storage.example.com/secret_bracket.stl",
                    "fileName": "secret_bracket.stl",
                    "originalName": "secret_bracket.stl",
                    "configJson": {"infill": 20},
                    "dfmAnalysisJson": {"warnings": []},
                }
            ],
            "allowedNextStatuses": ["quote_approved", "cancelled"],
            "quoteRejection": {"reasonLabel": "Price too high"},
        }

        masked = mask_order_response(order_dict)

        # Strict masked flag; unused guestVerificationRequired removed
        self.assertTrue(masked.get("masked"))
        self.assertNotIn("guestVerificationRequired", masked)

        # Safe top-level fields preserved
        self.assertEqual(masked["id"], "order-123")
        self.assertEqual(masked["orderNumber"], "FW-2026-123")
        self.assertEqual(masked["status"], "placed")
        self.assertEqual(masked["totalAmount"], 2560.0)

        # All PII, address components, tracking, notes, and future fields are absent
        for forbidden_key in (
            "billingName",
            "billingCompany",
            "contactEmail",
            "contactPhone",
            "deliveryLine1",
            "deliveryLine2",
            "deliveryCity",
            "deliveryState",
            "deliveryPincode",
            "trackingNumber",
            "notes",
            "specialInstructions",
            "customer",
            "quoteRejection",
            "futureStaffInternalField",
            "paymentSecretMetadata",
            "paymentRecord",
            "reviewedByStaff",
            "productionBlockedReason",
        ):
            self.assertNotIn(forbidden_key, masked)

        # Nested items expose ONLY approved fields (no file names, paths, URLs, or quoteLine)
        self.assertEqual(
            set(masked["items"][0].keys()),
            {"id", "quantity", "material", "unitPrice", "totalPrice"},
        )
        self.assertEqual(masked["items"][0]["material"], "PLA+")

        # Nested quoteLineItems expose ONLY approved commercial fields (no internalNotes, file names, or URLs)
        self.assertEqual(
            set(masked["quoteLineItems"][0].keys()),
            {"id", "quantity", "material", "unitPrice", "totalPrice", "status"},
        )
        self.assertEqual(masked["quoteLineItems"][0]["material"], "PLA+")
        self.assertEqual(masked["quoteLineItems"][0]["unitPrice"], 1000.0)
        self.assertNotIn("internalNotes", masked["quoteLineItems"][0])

        # Quote actions stripped
        self.assertEqual(masked["allowedNextStatuses"], [])


class TestGuestOrderRouteAccess(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.account_created = datetime(2026, 11, 1, 9, 0, 0, tzinfo=timezone.utc)
        self.order_created = datetime(2026, 11, 1, 10, 0, 0, tzinfo=timezone.utc)
        self.later_account_created = datetime(2026, 11, 2, 10, 0, 0, tzinfo=timezone.utc)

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
            createdAt=self.order_created,
            updatedAt=self.order_created,
            placedAt=self.order_created,
            sentToProductionAt=None,
            customerId="cust-1",
            contactEmail="shopper@example.com",
            trackingNumber="TRK-12345",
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
                    materialName="PLA",
                    folderPath="/api/files/models/my_model.stl",
                    unitPrice=2000.0,
                    totalPrice=2000.0,
                    quantity=1,
                    quoteLine=None,
                )
            ],
            # The same line model_dump carries below: get_order builds a
            # customer's quote lines from the Prisma rows.
            quoteLineItems=[_Row(id="ql-1", quantity=1, calculatedPrice=2000.0, totalPrice=2000.0,
                                 status="sent", internalNotes="Internal margin note")],
            model_dump=lambda: {
                "id": "guest-order-1",
                "userId": None,
                "orderNumber": "FW-GUEST-01",
                "status": "placed",
                "createdAt": self.order_created,
                "updatedAt": self.order_created,
                "totalAmount": 2500.0,
                "subtotal": 2000.0,
                "deliveryCost": 200.0,
                "taxAmount": 300.0,
                "billingName": "Guest Shopper",
                "billingCompany": "Guest Co",
                "contactEmail": "shopper@example.com",
                "contactPhone": "9876543210",
                "deliveryLine1": "123 Guest Rd",
                "deliveryCity": "Bengaluru",
                "deliveryState": "Karnataka",
                "deliveryPincode": "560001",
                "trackingNumber": "TRK-12345",
                "notes": "Confidential design",
                "customer": {
                    "id": "cust-1",
                    "name": "Guest Shopper",
                    "email": "shopper@example.com",
                    "phone": "9876543210",
                    "company": "Guest Co",
                    "address": "123 Guest Rd",
                    "city": "Bengaluru",
                    "state": "Karnataka",
                    "pincode": "560001",
                },
                "items": [
                    {
                        "id": "item-1",
                        "fileName": "my_model.stl",
                        "materialName": "PLA",
                        "folderPath": "/api/files/models/my_model.stl",
                        "fileUrl": "/api/files/models/my_model.stl",
                        "unitPrice": 2000.0,
                        "totalPrice": 2000.0,
                        "quantity": 1,
                    }
                ],
                "quoteLineItems": [
                    {
                        "id": "ql-1",
                        "quantity": 1,
                        "material": "PLA",
                        "calculatedPrice": 2000.0,
                        "totalPrice": 2000.0,
                        "status": "sent",
                        "internalNotes": "Internal margin note",
                    }
                ],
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
            createdAt=self.order_created,
            updatedAt=self.order_created,
            placedAt=self.order_created,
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
                    materialName="ABS",
                    folderPath="/api/files/models/owner_part.stl",
                    unitPrice=2500.0,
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
                        "materialName": "ABS",
                        "folderPath": "/api/files/models/owner_part.stl",
                        "unitPrice": 2500.0,
                        "totalPrice": 2500.0,
                        "quantity": 1,
                    }
                ],
                "quoteLineItems": [],
            },
        )

    async def test_anonymous_caller_receives_strict_masked_guest_order(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", current_user=None)

        self.assertTrue(res.get("masked"))
        self.assertNotIn("guestVerificationRequired", res)
        self.assertNotIn("billingName", res)
        self.assertNotIn("contactEmail", res)
        self.assertNotIn("deliveryLine1", res)
        self.assertNotIn("deliveryCity", res)
        self.assertNotIn("deliveryState", res)
        self.assertNotIn("deliveryPincode", res)
        self.assertNotIn("trackingNumber", res)
        self.assertNotIn("notes", res)
        self.assertNotIn("customer", res)
        # Uploaded 3D model file name and paths must be absent
        self.assertNotIn("fileName", res["items"][0])
        self.assertNotIn("folderPath", res["items"][0])
        self.assertNotIn("fileUrl", res["items"][0])
        # Staff internalNotes must be absent from quoteLineItems
        self.assertNotIn("internalNotes", res["quoteLineItems"][0])
        # Quote action capabilities must be stripped
        self.assertEqual(res.get("allowedNextStatuses"), [])

    async def test_matching_in_window_email_owner_receives_unmasked_guest_order_in_get_order(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        owner_by_email = {
            "id": "cust-user-99",
            "role": "customer",
            "email": "SHOPPER@EXAMPLE.COM",
            "createdAt": self.account_created,
        }
        # The only account with this address (#683's email-claim rule).
        db_mock.user.find_many = AsyncMock(return_value=[SimpleNamespace(id="cust-user-99", email="SHOPPER@EXAMPLE.COM")])

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", current_user=owner_by_email)

        self.assertNotIn("masked", res)
        self.assertEqual(res["billingName"], "Guest Shopper")
        self.assertEqual(res["contactEmail"], "shopper@example.com")
        self.assertEqual(res["deliveryLine1"], "123 Guest Rd")
        self.assertEqual(res["items"][0]["folderPath"], "/api/files/models/my_model.stl")

    async def test_matching_in_window_email_owner_receives_unmasked_guest_order_in_list_orders(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.count = AsyncMock(return_value=1)
        db_mock.activitylog.find_many = AsyncMock(return_value=[])  # closed drafts (#574)
        db_mock.order.find_many = AsyncMock(return_value=[self.guest_order])
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])

        owner_by_email = {
            "id": "cust-user-99",
            "role": "customer",
            "email": "shopper@example.com",
            "createdAt": self.account_created,
        }
        # The only account with this address (#683's email-claim rule).
        db_mock.user.find_many = AsyncMock(return_value=[SimpleNamespace(id="cust-user-99", email="shopper@example.com")])

        with patch.object(customer, "db", db_mock):
            res = await customer.list_orders(current_user=owner_by_email)

        self.assertEqual(len(res["orders"]), 1)
        listed_order = res["orders"][0]
        self.assertNotIn("masked", listed_order)
        self.assertEqual(listed_order["billingName"], "Guest Shopper")
        self.assertEqual(listed_order["contactEmail"], "shopper@example.com")
        self.assertEqual(listed_order["deliveryLine1"], "123 Guest Rd")
        self.assertEqual(listed_order["items"][0]["folderPath"], "/api/files/models/my_model.stl")

    async def test_unrelated_authenticated_caller_sees_guest_order_masked(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        unrelated_user = {
            "id": "other-user-1",
            "role": "customer",
            "email": "someone_else@example.com",
            "createdAt": self.account_created,
        }

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", current_user=unrelated_user)

        self.assertTrue(res.get("masked"))
        self.assertNotIn("billingName", res)
        self.assertNotIn("contactEmail", res)

    async def test_account_created_after_guest_order_cannot_claim_by_email(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        late_account = {
            "id": "late-user-1",
            "role": "customer",
            "email": "shopper@example.com",
            "createdAt": self.later_account_created,
        }

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", current_user=late_account)

        self.assertTrue(res.get("masked"))
        self.assertNotIn("billingName", res)
        self.assertNotIn("contactEmail", res)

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

        self.assertNotIn("masked", res)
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
        db_mock.activitylog.find_many = AsyncMock(return_value=[])  # closed drafts (#574)
        db_mock.order.find_many = AsyncMock(return_value=[self.guest_order])
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])

        with patch.object(customer, "db", db_mock):
            res = await customer.list_orders(
                ids="00000000-0000-0000-0000-000000000001",
                current_user=None,
            )

        self.assertEqual(len(res["orders"]), 1)
        listed_order = res["orders"][0]
        self.assertTrue(listed_order.get("masked"))
        self.assertNotIn("billingName", listed_order)
        self.assertNotIn("contactEmail", listed_order)
        self.assertNotIn("deliveryLine1", listed_order)
        self.assertNotIn("folderPath", listed_order["items"][0])
        self.assertEqual(listed_order.get("allowedNextStatuses"), [])

    async def test_list_orders_returns_unmasked_orders_for_staff(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.count = AsyncMock(return_value=1)
        db_mock.activitylog.find_many = AsyncMock(return_value=[])  # closed drafts (#574)
        db_mock.order.find_many = AsyncMock(return_value=[self.guest_order])
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])

        staff_user = {"id": "staff-1", "role": "admin", "email": "admin@fracktal.in"}

        with patch.object(customer, "db", db_mock):
            res = await customer.list_orders(
                current_user=staff_user,
            )

        self.assertEqual(len(res["orders"]), 1)
        listed_order = res["orders"][0]
        self.assertNotIn("masked", listed_order)
        self.assertEqual(listed_order["billingName"], "Guest Shopper")
        self.assertEqual(listed_order["contactEmail"], "shopper@example.com")
        self.assertEqual(listed_order["deliveryLine1"], "123 Guest Rd")
        self.assertEqual(listed_order["items"][0]["folderPath"], "/api/files/models/my_model.stl")


# ── #683: accounts that differ only by letter case claim nothing by email ────

class _Accounts:
    """The users table behind real tokens: find_unique by id (the session
    check) and the any-case email lookup."""

    def __init__(self, *users):
        self.rows = list(users)

    async def find_unique(self, where, **_):
        return next((u for u in self.rows if u.id == where.get("id")), None)

    async def find_many(self, where, take=None, **_):
        wanted = where["email"]["equals"].replace("\\%", "%").replace("\\_", "_").lower()
        found = [u for u in self.rows if u.email.lower() == wanted]
        return found[:take] if take else found


class CaseDuplicateAccountsSeeGuestOrdersMasked(unittest.IsolatedAsyncioTestCase):
    """A legacy pair `shopper@` / `SHOPPER@` (made before #683 normalised
    emails), each with a valid token, both made before the guest order: by
    email and window alone either would own it. Neither is the only account
    with the address, so the order stays masked and out of their order list.
    Through the real routes, with real tokens."""

    def setUp(self):
        TestGuestOrderRouteAccess.setUp(self)  # the guest order fixture
        from app.api.routes.auth import get_password_hash
        def account(uid, email):
            return SimpleNamespace(id=uid, name="Shopper", email=email, phone=None, company=None, role="customer",
                                   passwordHash=get_password_hash("a-long-password"),
                                   createdAt=self.account_created, totpEnabledAt=None, totpSecret=None)
        self.owner = account("77777777-7777-7777-7777-777777777777", "shopper@example.com")
        self.twin = account("88888888-8888-8888-8888-888888888888", "SHOPPER@example.com")
        self.accounts = _Accounts(self.owner, self.twin)

    async def _get(self, user, url):
        from httpx import ASGITransport, AsyncClient
        from app.api.routes import customer
        from app.api.routes.auth import issue_access_token
        from main import app
        captured = {}

        async def find_many(where=None, **kw):
            captured["where"] = where
            return [self.guest_order]

        db_mock = MagicMock()
        db_mock.user = self.accounts
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.order.find_many = AsyncMock(side_effect=find_many)
        db_mock.order.count = AsyncMock(return_value=1)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)
        db_mock.activitylog.find_many = AsyncMock(return_value=[])
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])
        auth_db = MagicMock()
        auth_db.user = self.accounts
        token = issue_access_token(user.id, user.role, user.passwordHash)
        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.auth.db", auth_db), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                res = await c.get(url, headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json(), captured.get("where")

    async def test_neither_twin_opens_the_guest_order(self):
        for user in (self.owner, self.twin):
            with self.subTest(email=user.email):
                body, _ = await self._get(user, "/api/customers/orders/guest-order-1")
                self.assertTrue(body.get("masked"), body)
                self.assertNotIn("billingName", body)
                self.assertNotIn("contactEmail", body)

    async def test_neither_twin_lists_the_guest_order(self):
        for user in (self.owner, self.twin):
            with self.subTest(email=user.email):
                body, where = await self._get(user, "/api/customers/orders/all")
                # Matched by account id only: no email condition at all.
                self.assertEqual(where["OR"], [{"userId": user.id}])
                # And a row that comes back anyway is masked.
                self.assertTrue(body["orders"][0].get("masked"), body)

    async def test_the_only_account_with_the_address_still_opens_and_lists_it(self):
        self.accounts.rows.remove(self.twin)
        body, _ = await self._get(self.owner, "/api/customers/orders/guest-order-1")
        self.assertNotIn("masked", body)
        self.assertEqual(body["billingName"], "Guest Shopper")
        body, where = await self._get(self.owner, "/api/customers/orders/all")
        self.assertIn("shopper@example.com", str(where["OR"]))
        self.assertNotIn("masked", body["orders"][0])
        self.assertEqual(body["orders"][0]["contactEmail"], "shopper@example.com")


if __name__ == "__main__":
    unittest.main()
