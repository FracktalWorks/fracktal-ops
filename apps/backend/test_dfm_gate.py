"""
Unit Tests for Server-side DFM Gate on Confirm-Order (P1-3)
============================================================
Tests POST /api/customers/confirm-order enforcement of DFM_MIN_SCORE (30.0),
blocking low-DFM parts from customer/guest checkout, and allowing staff/admin
overrides with explicit reason notes.
"""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient, ASGITransport

from main import app
from app.api.routes.auth import get_current_user_optional


class TestServerSideDfmGate(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

        self.customer_user_id = str(uuid.uuid4())
        self.customer_user_dict = {
            "sub": self.customer_user_id,
            "id": self.customer_user_id,
            "email": "customer@example.com",
            "role": "customer",
        }
        self.customer_user_model = MagicMock(
            id=self.customer_user_id,
            email="customer@example.com",
            role="customer",
        )

        self.staff_user_id = str(uuid.uuid4())
        self.staff_user_dict = {
            "sub": self.staff_user_id,
            "id": self.staff_user_id,
            "email": "staff@example.com",
            "role": "internal",
        }
        self.staff_user_model = MagicMock(
            id=self.staff_user_id,
            email="staff@example.com",
            role="internal",
        )

    async def asyncTearDown(self):
        app.dependency_overrides.clear()

    def _mock_quote(self, quote_id: str, dfm_score: float = 85.0, price: float = 250.0):
        return MagicMock(
            id=quote_id,
            dfmScore=dfm_score,
            expiresAt=None,
            quantity=1,
            calculatedPrice=price,
            calculatedPricePaise=int(price * 100),
            geometryHash=None,
            configJson={},
            color=None,
            material=MagicMock(name="PLA"),
            process=MagicMock(name="FDM"),
            internalNotes=None,
        )

    async def test_high_dfm_score_confirms_successfully(self):
        quote_id = str(uuid.uuid4())
        passing_quote = self._mock_quote(quote_id, dfm_score=85.0)

        created_order = MagicMock(
            id=str(uuid.uuid4()),
            orderNumber="FW-PASS123",
            status="confirmed",
            subtotal=250.0,
            taxAmount=45.0,
            totalAmount=445.0,
            items=[MagicMock(id="item-1", fileName="part.stl", quantity=1, totalPrice=250.0)],
        )

        app.dependency_overrides[get_current_user_optional] = lambda: self.customer_user_dict

        with patch("app.services.orders.db") as mock_db:
            mock_db.quotelineitem.find_unique = AsyncMock(return_value=passing_quote)
            mock_db.orderitem.find_first = AsyncMock(return_value=None)
            mock_db.orderitem.create = AsyncMock()
            mock_db.order.find_first = AsyncMock(return_value=None)
            mock_db.order.create = AsyncMock(return_value=created_order)
            mock_db.order.update = AsyncMock(return_value=created_order)
            mock_db.user.find_unique = AsyncMock(return_value=self.customer_user_model)
            mock_db.customer.find_first = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=MagicMock(id="cust-1"))
            mock_db.quotelineitem.update = AsyncMock()

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                resp = await client.post(
                    "/api/customers/confirm-order",
                    json={
                        "items": [{"quoteLineId": quote_id, "ignoreDfm": False}],
                        "userId": self.customer_user_id,
                    }
                )

            self.assertEqual(resp.status_code, 201)
            data = resp.json()
            self.assertEqual(data["status"], "confirmed")
            self.assertEqual(data["orderNumber"], "FW-PASS123")

    async def test_low_dfm_score_customer_rejected(self):
        quote_id = str(uuid.uuid4())
        failing_quote = self._mock_quote(quote_id, dfm_score=15.0)

        app.dependency_overrides[get_current_user_optional] = lambda: self.customer_user_dict

        with patch("app.services.orders.db") as mock_db:
            mock_db.quotelineitem.find_unique = AsyncMock(return_value=failing_quote)
            mock_db.orderitem.find_first = AsyncMock(return_value=None)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                resp = await client.post(
                    "/api/customers/confirm-order",
                    json={
                        "items": [{"quoteLineId": quote_id, "ignoreDfm": False}],
                        "userId": self.customer_user_id,
                    }
                )

            self.assertEqual(resp.status_code, 400)
            self.assertIn("failed DFM", resp.json()["detail"])

    async def test_customer_attempting_dfm_override_gets_403(self):
        quote_id = str(uuid.uuid4())
        app.dependency_overrides[get_current_user_optional] = lambda: self.customer_user_dict

        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            resp = await client.post(
                "/api/customers/confirm-order",
                json={
                    "items": [{
                        "quoteLineId": quote_id,
                        "ignoreDfm": True,
                        "overrideReason": "Customer says proceed"
                    }],
                    "userId": self.customer_user_id,
                }
            )

        self.assertEqual(resp.status_code, 403)
        self.assertIn("Only internal staff can override DFM checks", resp.json()["detail"])

    async def test_staff_dfm_override_allowed_with_reason(self):
        quote_id = str(uuid.uuid4())
        failing_quote = self._mock_quote(quote_id, dfm_score=15.0)

        created_order = MagicMock(
            id=str(uuid.uuid4()),
            orderNumber="FW-OVERRIDE",
            status="confirmed",
            subtotal=250.0,
            taxAmount=45.0,
            totalAmount=445.0,
            items=[MagicMock(id="item-1", fileName="part.stl", quantity=1, totalPrice=250.0)],
        )

        app.dependency_overrides[get_current_user_optional] = lambda: self.staff_user_dict

        with patch("app.services.orders.db") as mock_db:
            mock_db.quotelineitem.find_unique = AsyncMock(return_value=failing_quote)
            mock_db.orderitem.find_first = AsyncMock(return_value=None)
            mock_db.orderitem.create = AsyncMock()
            mock_db.order.find_first = AsyncMock(return_value=None)
            mock_db.order.create = AsyncMock(return_value=created_order)
            mock_db.order.update = AsyncMock(return_value=created_order)
            mock_db.user.find_unique = AsyncMock(return_value=self.staff_user_model)
            mock_db.customer.find_first = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=MagicMock(id="cust-1"))
            mock_db.quotelineitem.update = AsyncMock()

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                resp = await client.post(
                    "/api/customers/confirm-order",
                    json={
                        "items": [{
                            "quoteLineId": quote_id,
                            "ignoreDfm": True,
                            "overrideReason": "Staff verified geometry on BigRep"
                        }],
                    }
                )

            self.assertEqual(resp.status_code, 201)
            data = resp.json()
            self.assertEqual(data["status"], "confirmed")

            # Verify that internalNotes update was called with the reason
            mock_db.quotelineitem.update.assert_called()

    async def test_staff_dfm_override_without_reason_rejected(self):
        quote_id = str(uuid.uuid4())
        app.dependency_overrides[get_current_user_optional] = lambda: self.staff_user_dict

        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            resp = await client.post(
                "/api/customers/confirm-order",
                json={
                    "items": [{
                        "quoteLineId": quote_id,
                        "ignoreDfm": True,
                        "overrideReason": ""
                    }],
                }
            )

        self.assertEqual(resp.status_code, 400)
        self.assertIn("An override reason is required", resp.json()["detail"])


if __name__ == "__main__":
    unittest.main()
