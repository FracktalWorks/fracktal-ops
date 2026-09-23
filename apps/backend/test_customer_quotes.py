"""
GET /api/customers/quotes — real fix for issue #156 ("My Quotes" never
showed a sent quote) / docs/ORDER-QUOTE-FLOW-AUDIT-2026-09-02.md's
Finding 1.

Live-DB integration test, same style as test_quotes_list.py -- exercises
the real ownership-scoping query (Customer-email match OR Project.userId
match), the draft-exclusion rule, and the customer-field redaction
(_serialize_line_item's for_customer=True), plus the cross-customer
isolation guarantee that actually matters for a PII-adjacent endpoint
like this one: one customer must never see another's quotes.
"""

import unittest
import uuid
from datetime import datetime, timedelta
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token


from local_db_guard import require_local_database


def setUpModule():
    # Writes real rows: refuse anything but a local database (see local_db_guard).
    require_local_database()


class TestCustomerQuotesList(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if not db.is_connected():
            await db.connect()

        self.email = f"quote_owner_{uuid.uuid4()}@example.com"
        self.other_email = f"other_customer_{uuid.uuid4()}@example.com"

        self.user = await db.user.create(data={
            "id": str(uuid.uuid4()), "email": self.email,
            "role": "customer", "name": "Quote Owner",
        })
        self.token = create_access_token(data={"sub": self.user.id, "role": "customer"})

        self.customer = await db.customer.create(data={
            "id": str(uuid.uuid4()), "email": self.email, "name": "Quote Owner",
        })
        self.other_customer = await db.customer.create(data={
            "id": str(uuid.uuid4()), "email": self.other_email, "name": "Someone Else",
        })

        self.project = await db.project.create(data={
            "id": str(uuid.uuid4()), "name": "My Project",
            "userId": self.user.id, "status": "in_review",
        })

        now = datetime.utcnow()

        # Owned, customer-email-matched, "sent" -- must appear.
        self.sent_quote = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()), "customer": {"connect": {"id": self.customer.id}},
            "status": "sent", "quantity": 2, "calculatedPrice": 500.0,
            "taxAmount": 90.0, "shippingPrice": 50.0, "createdAt": now,
            "materialCost": 200.0, "internalNotes": "do not leak this",
        })
        # Owned via Project.userId instead of Customer, "accepted" -- must appear.
        self.project_quote = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()), "project": {"connect": {"id": self.project.id}},
            "status": "accepted", "quantity": 1, "calculatedPrice": 120.0,
            "taxAmount": 21.6, "shippingPrice": 0.0, "createdAt": now - timedelta(hours=1),
        })
        # Owned, but still "draft" -- must NOT appear (never a customer-visible state).
        self.draft_quote = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()), "customer": {"connect": {"id": self.customer.id}},
            "status": "draft", "quantity": 1, "calculatedPrice": 10.0, "createdAt": now,
        })
        # A different customer's "sent" quote -- must NOT appear (isolation).
        self.other_quote = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()), "customer": {"connect": {"id": self.other_customer.id}},
            "status": "sent", "quantity": 1, "calculatedPrice": 999.0, "createdAt": now,
        })

    async def asyncTearDown(self):
        for item_id in (self.sent_quote.id, self.project_quote.id, self.draft_quote.id, self.other_quote.id):
            try:
                await db.quotelineitem.delete(where={"id": item_id})
            except Exception:
                pass
        try:
            await db.project.delete(where={"id": self.project.id})
        except Exception:
            pass
        try:
            await db.customer.delete(where={"id": self.customer.id})
            await db.customer.delete(where={"id": self.other_customer.id})
        except Exception:
            pass
        try:
            await db.user.delete(where={"id": self.user.id})
        except Exception:
            pass
        if db.is_connected():
            await db.disconnect()

    async def test_requires_authentication(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.get("/api/customers/quotes")
        self.assertEqual(resp.status_code, 401, msg=resp.text)

    async def test_returns_own_quotes_via_both_ownership_paths_excludes_draft_and_others(self):
        headers = {"Authorization": f"Bearer {self.token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.get("/api/customers/quotes", headers=headers)
        self.assertEqual(resp.status_code, 200, msg=resp.text)
        body = resp.json()
        ids = {q["id"] for q in body["quotes"]}

        self.assertIn(self.sent_quote.id, ids, "Customer-email-owned sent quote must appear")
        self.assertIn(self.project_quote.id, ids, "Project.userId-owned accepted quote must appear")
        self.assertNotIn(self.draft_quote.id, ids, "Draft is never a customer-visible state")
        self.assertNotIn(self.other_quote.id, ids, "Must never leak another customer's quote")
        self.assertEqual(len(ids), 2)

    async def test_hides_internal_only_fields_from_the_customer_response(self):
        headers = {"Authorization": f"Bearer {self.token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.get("/api/customers/quotes", headers=headers)
        body = resp.json()
        sent = next(q for q in body["quotes"] if q["id"] == self.sent_quote.id)
        self.assertNotIn("materialCost", sent, "margin-revealing cost fields must not reach the customer")
        self.assertNotIn("internalNotes", sent, "staff notes must not reach the customer")
        self.assertEqual(sent["status"], "sent")
        self.assertEqual(sent["calculatedPrice"], 500.0)

    async def test_newest_first_ordering(self):
        headers = {"Authorization": f"Bearer {self.token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.get("/api/customers/quotes", headers=headers)
        body = resp.json()
        returned_ids = [q["id"] for q in body["quotes"]]
        self.assertEqual(returned_ids, [self.sent_quote.id, self.project_quote.id])

    async def test_order_linked_quote_visibility_and_status_sync(self):
        # 1. Create an order in 'placed' status for the user
        order_id = str(uuid.uuid4())
        order = await db.order.create(data={
            "id": order_id,
            "orderNumber": f"FW-TEST-{int(datetime.utcnow().timestamp()*1000)}",
            "userId": self.user.id,
            "customerId": self.customer.id,
            "status": "placed",
            "deliveryMethod": "standard",
            "deliveryCost": 50.0,
            "estimatedDays": 5,
            "paymentMethod": "card",
            "subtotal": 100.0,
            "taxAmount": 18.0,
            "totalAmount": 168.0,
        })

        # 2. Create a quote line linked to that order with updated price 350.0
        quote_id = str(uuid.uuid4())
        quote = await db.quotelineitem.create(data={
            "id": quote_id,
            "orderId": order_id,
            "status": "sent",
            "quantity": 1,
            "calculatedPrice": 350.0,
            "taxAmount": 63.0,
            "shippingPrice": 50.0,
        })

        try:
            # 3. Verify quote is visible in GET /api/customers/quotes with the new price
            headers = {"Authorization": f"Bearer {self.token}"}
            async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                resp = await ac.get("/api/customers/quotes", headers=headers)
            self.assertEqual(resp.status_code, 200, msg=resp.text)
            body = resp.json()
            order_quotes = [q for q in body["quotes"] if q["id"] == quote_id]
            self.assertEqual(len(order_quotes), 1, "Order-linked quote must appear in customer quotes list")
            self.assertEqual(order_quotes[0]["calculatedPrice"], 350.0)

            # 4. Accept the quote
            async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                accept_resp = await ac.patch(
                    f"/api/quotes/{quote_id}/status",
                    headers=headers,
                    json={"status": "accepted"},
                )
            self.assertEqual(accept_resp.status_code, 200, msg=accept_resp.text)

            # 5. Order should advance from 'placed' to 'confirmed', and totals should sync
            updated_order = await db.order.find_unique(where={"id": order_id})
            self.assertIsNotNone(updated_order)
            self.assertEqual(updated_order.status, "confirmed")
            self.assertEqual(updated_order.subtotal, 350.0)
            self.assertEqual(updated_order.totalAmount, round(350.0 + 350.0 * 0.18 + 50.0, 2))
        finally:
            try:
                await db.quotelineitem.delete(where={"id": quote_id})
            except Exception:
                pass
            try:
                await db.order.delete(where={"id": order_id})
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
