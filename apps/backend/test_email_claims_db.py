"""Claiming guest records by email (2026-10-26 audit).

Registering doesn't prove an email address is yours, and a new account with a
guest customer's email saw their orders (name, phone, address) and could act
on their quotes. An email match now counts only for records made after the
account existed. Runs against a local Postgres only (local_db_guard).
"""

import unittest
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, cast

from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport

from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token
from local_db_guard import require_local_database
from money_fixtures import paise_rows


def setUpModule():
    require_local_database()


class EmailClaims(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if db.is_connected():
            try:
                await db.disconnect()
            except Exception:
                pass
        await db.connect()
        self.tag = uuid.uuid4().hex[:8]
        self.email = f"guest_{self.tag}@example.com"
        self.customer = await db.customer.create(data={
            "name": "Asha Rao", "email": self.email, "phone": "9000000000", "address": "12 MG Road",
        })
        self.order = await self._order()
        self.quote = await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "calculatedPrice": 100.0, "status": "sent", "sentAt": datetime.now(timezone.utc),
            "customer": {"connect": {"id": self.customer.id}}, "order": {"connect": {"id": self.order.id}},
        })))
        self.users: list = []
        self.extra_orders: list = []

    async def asyncTearDown(self):
        await db.quotelineitem.delete_many(where={"customerId": self.customer.id})
        await db.order.delete_many(where={"customerId": self.customer.id})
        await db.order.delete_many(where={"id": {"in": self.extra_orders}})
        await db.customer.delete(where={"id": self.customer.id})
        for u in self.users:
            await db.user.delete(where={"id": u.id})
        await db.disconnect()

    async def _order(self):
        return await db.order.create(data=paise_rows(cast(Any, {
            "orderNumber": f"FW-EC-{uuid.uuid4().hex[:8]}", "status": "placed", "deliveryMethod": "standard",
            "deliveryCost": 40.0, "estimatedDays": 7, "paymentMethod": "pay_later",
            "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 158.0,
            "customer": {"connect": {"id": self.customer.id}},
        })))

    async def _account(self, created_at=None):
        data: dict = {"id": str(uuid.uuid4()), "email": self.email, "role": "customer", "name": "Someone"}
        if created_at:
            data["createdAt"] = created_at
        user = await db.user.create(data=cast(Any, data))
        self.users.append(user)
        return {"Authorization": f"Bearer {create_access_token(data={'sub': user.id, 'role': 'customer'})}"}

    async def test_a_new_account_with_a_guests_email_sees_none_of_their_orders(self):
        h = await self._account()  # made after the guest's order
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            orders = (await c.get("/api/customers/orders/all", headers=h)).json()["orders"]
            r_quotes = await c.get("/api/customers/quotes", headers=h)
            self.assertEqual(r_quotes.status_code, 200, r_quotes.text)
            quotes = r_quotes.json()["quotes"]
            r = await c.patch(f"/api/quotes/{self.quote.id}/status", headers=h, json={"status": "rejected", "reasonCode": "price"})
        self.assertEqual([o["id"] for o in orders], [])
        self.assertNotIn(self.quote.id, [q.get("id") for q in quotes])
        self.assertEqual(r.status_code, 403, r.text)

    async def test_nor_a_guest_order_matched_only_by_its_contact_email(self):
        # #448's order snapshot (contactEmail) is a second way to match by email.
        snap = await db.order.create(data=paise_rows(cast(Any, {
            "orderNumber": f"FW-EC-{uuid.uuid4().hex[:8]}", "status": "placed", "deliveryMethod": "standard",
            "deliveryCost": 40.0, "estimatedDays": 7, "paymentMethod": "pay_later",
            "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 158.0, "contactEmail": self.email,
        })))
        self.extra_orders.append(snap.id)
        h = await self._account()
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            orders = (await c.get("/api/customers/orders/all", headers=h)).json()["orders"]
        self.assertNotIn(snap.id, [o["id"] for o in orders])

    async def test_an_account_still_finds_an_order_placed_without_logging_in(self):
        # The account existed first; its owner checked out as a guest later.
        h = await self._account(created_at=datetime.now(timezone.utc) - timedelta(days=30))
        later = await self._order()
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            orders = (await c.get("/api/customers/orders/all", headers=h)).json()["orders"]
        self.assertIn(later.id, [o["id"] for o in orders])


if __name__ == "__main__":
    unittest.main()
