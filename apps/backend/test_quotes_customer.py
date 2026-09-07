"""
GET /api/customers/quotes — Customer Quotes Visibility Test
===========================================================
Ensures that quotes requested by customers and staff-sent quotes are visible
in the "My Quotes" page, while direct self-service checkouts are NOT incorrectly
inferred as internally "Approved" quotes.
"""

import unittest
import uuid
from datetime import datetime, timedelta
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token


class TestCustomerQuotesVisibility(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if not db.is_connected():
            await db.connect()
        self.customer = await db.customer.create(data={
            "id": str(uuid.uuid4()),
            "email": f"test_{uuid.uuid4()}@example.com",
            "name": "Test Customer",
        })
        self.user = await db.user.create(data={
            "id": str(uuid.uuid4()),
            "email": self.customer.email,
            "role": "customer",
            "name": "Test Customer",
        })
        self.staff_user = await db.user.create(data={
            "id": str(uuid.uuid4()),
            "email": f"staff_{uuid.uuid4()}@example.com",
            "role": "internal",
            "name": "Staff User",
        })
        self.customer_token = create_access_token(data={"sub": self.user.id, "email": self.user.email, "role": "customer"})

        self.project = await db.project.create(data={
            "id": str(uuid.uuid4()),
            "name": "Test Project",
            "user": {"connect": {"id": self.user.id}},
            "status": "configuring"
        })

        # 1. A self-service direct checkout order quote line
        self.direct_order = await db.order.create(data={
            "id": str(uuid.uuid4()),
            "orderNumber": f"FW-{uuid.uuid4().hex[:6]}",
            "status": "confirmed",
            "user": {"connect": {"id": self.user.id}},
            "customer": {"connect": {"id": self.customer.id}},
            "deliveryMethod": "pickup",
            "deliveryCost": 0.0,
            "estimatedDays": 3,
            "paymentMethod": "bank_transfer",
            "subtotal": 100.0,
            "taxAmount": 18.0,
            "totalAmount": 118.0,
        })
        self.direct_quote = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "project": {"connect": {"id": self.project.id}},
            "order": {"connect": {"id": self.direct_order.id}},
            "status": "accepted",  # confirm_order sets this to accepted
            "calculatedPrice": 100.0,
            "createdAt": datetime.utcnow() - timedelta(days=2),
            # Notice statusActorId is NULL because no staff reviewed it
        })

        # 2. A staff-sent quote
        self.sent_quote = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "project": {"connect": {"id": self.project.id}},
            "status": "sent",
            "calculatedPrice": 200.0,
            "createdAt": datetime.utcnow() - timedelta(days=1),
            "statusActorId": self.staff_user.id,
        })

        # 3. A staff-reviewed and customer-accepted quote (with order)
        self.accepted_order = await db.order.create(data={
            "id": str(uuid.uuid4()),
            "orderNumber": f"FW-{uuid.uuid4().hex[:6]}",
            "status": "confirmed",
            "user": {"connect": {"id": self.user.id}},
            "customer": {"connect": {"id": self.customer.id}},
            "deliveryMethod": "pickup",
            "deliveryCost": 0.0,
            "estimatedDays": 3,
            "paymentMethod": "bank_transfer",
            "subtotal": 300.0,
            "taxAmount": 54.0,
            "totalAmount": 354.0,
        })
        self.accepted_quote = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "project": {"connect": {"id": self.project.id}},
            "order": {"connect": {"id": self.accepted_order.id}},
            "status": "accepted",
            "calculatedPrice": 300.0,
            "createdAt": datetime.utcnow(),
            "statusActorId": self.staff_user.id,  # Staff previously sent it
        })

    async def asyncTearDown(self):
        for q_id in (self.direct_quote.id, self.sent_quote.id, self.accepted_quote.id):
            try:
                await db.quotelineitem.delete(where={"id": q_id})
            except Exception:
                pass
        for o_id in (self.direct_order.id, self.accepted_order.id):
            try:
                await db.order.delete(where={"id": o_id})
            except Exception:
                pass
        try:
            await db.project.delete(where={"id": self.project.id})
            await db.customer.delete(where={"id": self.customer.id})
            await db.user.delete(where={"id": self.user.id})
            await db.user.delete(where={"id": self.staff_user.id})
        except Exception:
            pass
        if db.is_connected():
            await db.disconnect()

    async def test_customer_quotes_list_visibility(self):
        headers = {"Authorization": f"Bearer {self.customer_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.get("/api/customers/quotes", headers=headers)
            self.assertEqual(resp.status_code, 200, msg=resp.text)
            body = resp.json()
            quotes = body.get("quotes", [])
            
            self.assertEqual(len(quotes), 1)
            group = quotes[0]
            self.assertEqual(group["projectId"], self.project.id)
            
            # Direct quote should be excluded, so we should only have 2 items in the group
            items = group.get("items", [])
            self.assertEqual(len(items), 2)
            
            item_ids = [item["id"] for item in items]
            self.assertIn(self.sent_quote.id, item_ids)
            self.assertIn(self.accepted_quote.id, item_ids)
            self.assertNotIn(self.direct_quote.id, item_ids)

    async def test_auth_protection(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.get("/api/customers/quotes")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["quotes"], [])

if __name__ == "__main__":
    unittest.main()
