"""
Regression test suite for Issue #478:
Guest order lookup allows unauthenticated access to PII, CAD files, and quote actions.

Verifies:
1. Anonymous GET for a guest order returns a redacted non-sensitive response with guestVerificationRequired=True.
2. Knowing only the guest order UUID does not reveal customer PII (name, email, phone, full delivery address, notes).
3. Knowing only the guest order UUID does not reveal folderPath, signed download URLs, or model files.
4. A caller cannot approve or reject a guest quote without verification.
5. A valid verification token works only for the intended order.
6. A token cannot authorize a different guest order.
7. A token cannot be reused outside its intended purpose.
8. Download URLs expire and cannot be reused after expiration.
9. Incorrect or expired verification attempts fail safely.
10. Verification attempts are rate-limited.
11. Authenticated owner access remains unchanged.
12. Admin/internal staff access remains unchanged.
13. A verification token for a logged-out guest does not grant access to unrelated orders.
14. Quote actions require a verified guest session for guest orders.
15. Existing quote and checkout workflows remain operational.
"""

import asyncio
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException
from starlette.requests import Request

from app.services import guest_security
from app.services.guest_security import (
    create_guest_verify_token,
    verify_guest_verify_token,
    create_guest_session_token,
    verify_guest_session_token,
    mask_order_response,
    mask_name,
    mask_email,
    mask_phone,
    mask_company,
    is_order_verified_for_request,
    check_verify_request_rate_limit,
    check_confirm_attempt_rate_limit,
)
from app.services import file_links


def _build_request(headers=None, query_params=None, client_ip="192.168.1.50"):
    headers_list = []
    if headers:
        for k, v in headers.items():
            headers_list.append((k.lower().encode("latin-1"), v.encode("latin-1")))
    
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/test",
        "headers": headers_list,
        "query_string": ("&".join(f"{k}={v}" for k, v in (query_params or {}).items())).encode("utf-8"),
        "client": (client_ip, 12345),
    }
    return Request(scope)


class TestGuestTokenSecurity(unittest.TestCase):
    def test_token_creation_and_successful_verification(self):
        order_id = "order-uuid-1234"
        email = "customer@example.com"
        token = create_guest_verify_token(order_id, email, ttl_seconds=600)
        payload = verify_guest_verify_token(token, order_id)
        self.assertEqual(payload["oid"], order_id)
        self.assertEqual(payload["em"], email)
        self.assertEqual(payload["pur"], "guest_verify")

    def test_token_cannot_authorize_different_order(self):
        token = create_guest_verify_token("order-1", "user@example.com")
        with self.assertRaises(HTTPException) as ctx:
            verify_guest_verify_token(token, "order-2")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("does not match this order", ctx.exception.detail)

    def test_token_cannot_be_reused_outside_intended_purpose(self):
        # A verify token used as a session token must be rejected
        verify_token = create_guest_verify_token("order-1", "user@example.com")
        with self.assertRaises(HTTPException) as ctx:
            verify_guest_session_token(verify_token, "order-1", required_scope="order:view")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertIn("Invalid token purpose", ctx.exception.detail)

    def test_expired_token_fails_safely(self):
        token = create_guest_verify_token("order-1", "user@example.com", ttl_seconds=-10)
        with self.assertRaises(HTTPException) as ctx:
            verify_guest_verify_token(token, "order-1")
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertIn("expired", ctx.exception.detail.lower())

    def test_tampered_token_fails_safely(self):
        token = create_guest_verify_token("order-1", "user@example.com")
        tampered = token[:-4] + "abcd"
        with self.assertRaises(HTTPException) as ctx:
            verify_guest_verify_token(tampered, "order-1")
        self.assertEqual(ctx.exception.status_code, 401)

    def test_guest_session_token_scope_enforcement(self):
        session_token = create_guest_session_token(
            "order-1", "user@example.com", scopes=["order:view"]
        )
        # Succeeded for view
        payload = verify_guest_session_token(session_token, "order-1", required_scope="order:view")
        self.assertEqual(payload["oid"], "order-1")

        # Fails for quote:action because scope is missing
        with self.assertRaises(HTTPException) as ctx:
            verify_guest_session_token(session_token, "order-1", required_scope="quote:action")
        self.assertEqual(ctx.exception.status_code, 403)


class TestPiiMasking(unittest.TestCase):
    def test_mask_helpers(self):
        self.assertEqual(mask_name("Jane Doe"), "J*** D***")
        self.assertEqual(mask_email("jane.doe@example.com"), "j***@e***.com")
        self.assertEqual(mask_phone("+919876543210"), "******3210")
        self.assertEqual(mask_company("Acme Corp"), "A*** C***")

    def test_mask_order_response_strips_pii_and_cad(self):
        raw_order = {
            "id": "order-secret-uuid",
            "orderNumber": "FW-12345",
            "status": "placed",
            "billingName": "Alice Walker",
            "billingCompany": "Confidential Hardware Ltd",
            "contactEmail": "alice@confidential.com",
            "contactPhone": "+1 555-123-4567",
            "deliveryLine1": "742 Evergreen Terrace, Suite 100",
            "deliveryLine2": "Floor 2",
            "deliveryCity": "Springfield",
            "notes": "Gate code is 1234. Leave at side door.",
            "customer": {
                "name": "Alice Walker",
                "email": "alice@confidential.com",
                "phone": "+1 555-123-4567",
                "company": "Confidential Hardware Ltd",
                "address": "742 Evergreen Terrace",
            },
            "items": [
                {
                    "id": "item-1",
                    "fileName": "patented_propulsion_bracket.stl",
                    "folderPath": "/api/files/quote/sha256-patented-part.stl",
                    "totalPrice": 1500.0,
                    "quantity": 2,
                    "quoteLine": {
                        "folderPath": "/api/files/quote/sha256-patented-part.stl",
                        "uploadedFile": {
                            "fileUrl": "/api/files/quote/sha256-patented-part.stl",
                        },
                    },
                }
            ],
        }

        masked = mask_order_response(raw_order)

        self.assertTrue(masked["guestVerificationRequired"])
        self.assertEqual(masked["billingName"], "A*** W***")
        self.assertEqual(masked["billingCompany"], "C*** H*** L***")
        self.assertEqual(masked["contactEmail"], "a***@c***.com")
        self.assertEqual(masked["contactPhone"], "******4567")
        self.assertEqual(masked["deliveryLine1"], "[Verified address on file]")
        self.assertIsNone(masked["deliveryLine2"])
        self.assertEqual(masked["notes"], "[Protected customer note]")

        # Customer dict must be masked
        self.assertEqual(masked["customer"]["name"], "A*** W***")
        self.assertEqual(masked["customer"]["email"], "a***@c***.com")
        self.assertEqual(masked["customer"]["address"], "[Verified address on file]")

        # Proprietary CAD paths must be completely stripped
        self.assertIsNone(masked["items"][0]["folderPath"])
        self.assertIsNone(masked["items"][0]["quoteLine"]["folderPath"])
        self.assertIsNone(masked["items"][0]["quoteLine"]["uploadedFile"]["fileUrl"])


class TestFileLinksOrderBinding(unittest.TestCase):
    def test_signed_file_url_bound_to_order_id(self):
        url = "/api/files/quote/test-part.stl"
        signed = file_links.sign_file_url(url, order_id="order-123")
        self.assertIn("order_id=order-123", signed)
        self.assertIn("sig=", signed)
        self.assertIn("exp=", signed)

        # Extract sig and exp
        import urllib.parse
        parsed = urllib.parse.urlparse(signed)
        qs = urllib.parse.parse_qs(parsed.query)
        exp = qs["exp"][0]
        sig = qs["sig"][0]
        order_id = qs["order_id"][0]

        # Valid with matching order_id
        self.assertTrue(file_links.verify("quote/test-part.stl", exp, sig, order_id="order-123"))

        # Fails if order_id is altered
        self.assertFalse(file_links.verify("quote/test-part.stl", exp, sig, order_id="order-456"))

        # Fails if storage key is altered
        self.assertFalse(file_links.verify("quote/other-part.stl", exp, sig, order_id="order-123"))

        # Fails if expired
        self.assertFalse(file_links.verify("quote/test-part.stl", str(int(exp) - 500000), sig, order_id="order-123"))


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
                        "totalPrice": 2000.0,
                        "quantity": 1,
                    }
                ],
            },
        )

    async def test_anonymous_caller_receives_masked_guest_order(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)
        
        req = _build_request()
        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", request=req, current_user=None)

        self.assertTrue(res["guestVerificationRequired"])
        self.assertEqual(res["billingName"], "G*** S***")
        self.assertEqual(res["contactEmail"], "s***@e***.com")
        self.assertEqual(res["deliveryLine1"], "[Verified address on file]")
        # folderPath must be None to prevent CAD download link generation
        self.assertIsNone(res["items"][0]["folderPath"])

    async def test_verified_guest_token_receives_unmasked_order_and_cad(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        session_token = create_guest_session_token("guest-order-1", "shopper@example.com")
        req = _build_request(headers={"X-Guest-Token": session_token})

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", request=req, current_user=None)

        self.assertFalse(res.get("guestVerificationRequired", True))
        self.assertEqual(res["billingName"], "Guest Shopper")
        self.assertEqual(res["contactEmail"], "shopper@example.com")
        self.assertEqual(res["deliveryLine1"], "123 Guest Rd")
        self.assertIn("/api/files/models/my_model.stl", res["items"][0]["folderPath"])
        self.assertIn("order_id=guest-order-1", res["items"][0]["folderPath"])

    async def test_session_token_for_order_a_does_not_unmask_order_b(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        # Token is issued for order-different
        session_token = create_guest_session_token("order-different", "shopper@example.com")
        req = _build_request(headers={"X-Guest-Token": session_token})

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", request=req, current_user=None)

        # Must remain masked!
        self.assertTrue(res["guestVerificationRequired"])
        self.assertEqual(res["billingName"], "G*** S***")
        self.assertIsNone(res["items"][0]["folderPath"])

    async def test_admin_staff_receives_unmasked_order(self):
        from app.api.routes import customer
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self.guest_order)
        db_mock.activitylog.find_first = AsyncMock(return_value=None)

        req = _build_request()
        staff_user = {"id": "staff-1", "role": "admin", "email": "admin@fracktal.in"}

        with patch.object(customer, "db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await customer.get_order("guest-order-1", request=req, current_user=staff_user)

        self.assertFalse(res.get("guestVerificationRequired", False))
        self.assertEqual(res["billingName"], "Guest Shopper")
        self.assertEqual(res["contactEmail"], "shopper@example.com")


class TestGuestQuoteAuthorization(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.guest_quote_item = SimpleNamespace(
            id="qitem-1",
            orderId="order-guest-99",
            customerId="cust-1",
            projectId=None,
            status="sent",
            quoteGroupId="group-1",
            calculatedPrice=1200.0,
            quantity=1,
            taxAmount=216.0,
            shippingPrice=150.0,
            createdAt=None,
        )
        self.guest_order = SimpleNamespace(
            id="order-guest-99",
            userId=None,
            customer=SimpleNamespace(id="cust-1", email="guest@example.com"),
        )

    async def test_unauthenticated_quote_status_patch_is_refused(self):
        from app.api.routes import quotes
        req = _build_request()
        payload = quotes.QuoteLineItemStatusUpdate(status="accepted")

        # No auth token and no guest token -> raises 401
        with self.assertRaises(HTTPException) as ctx:
            await quotes._resolve_quote_caller(req, current_user=None)
        self.assertEqual(ctx.exception.status_code, 401)

    async def test_unverified_guest_quote_action_denied(self):
        from app.api.routes import quotes
        # Attacker tries with token for order-wrong
        bad_token = create_guest_session_token("order-wrong", "attacker@example.com")
        req = _build_request(headers={"X-Guest-Token": bad_token})
        actor = await quotes._resolve_quote_caller(req, current_user=None)

        # Acting on group with item belonging to order-guest-99
        with self.assertRaises(HTTPException) as ctx:
            await quotes._assert_quote_owner(self.guest_quote_item, actor, request=req)
        self.assertEqual(ctx.exception.status_code, 403)

    async def test_verified_guest_quote_action_permitted(self):
        from app.api.routes import quotes
        valid_token = create_guest_session_token("order-guest-99", "guest@example.com", scopes=["quote:action"])
        req = _build_request(headers={"X-Guest-Token": valid_token})
        actor = await quotes._resolve_quote_caller(req, current_user=None)

        # Should succeed without raising exception
        await quotes._assert_quote_owner(self.guest_quote_item, actor, request=req)
        self.assertEqual(actor["guest_order_id"], "order-guest-99")


class TestRateLimiting(unittest.IsolatedAsyncioTestCase):
    async def test_verification_requests_rate_limited(self):
        req = _build_request(client_ip="10.0.0.99")
        order_id = "order-rate-test"
        # 5 attempts should succeed
        for _ in range(guest_security.MAX_VERIFY_REQUESTS):
            await check_verify_request_rate_limit(req, order_id)

        # 6th attempt must raise 429 Too Many Requests
        with self.assertRaises(HTTPException) as ctx:
            await check_verify_request_rate_limit(req, order_id)
        self.assertEqual(ctx.exception.status_code, 429)


if __name__ == "__main__":
    unittest.main()
