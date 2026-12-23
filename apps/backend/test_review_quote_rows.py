"""
#433: a submitted (review-before-payment) order as staff and the customer see it.

Found live 2026-10-23 on FW-1A16767E387 (2 parts, Standard delivery Rs 40):
  - the customer's quote page showed Rs 578.94 (shipping 0) while paying
    charges the order total, Rs 618.94 (delivery 40);
  - All Quotes could not tell the customer's own priced lines from staff's
    quote, or which customer they belonged to, so one request showed as two
    rows ("Accepted" with no customer, and "Sent").

GET /api/quotes/ now says which lines staff sent (sentAt), names the
order's customer on the customer's own lines, and gives each submitted
order's review stage; GET /api/quotes/groups/{id} charges the order's
delivery.
"""

import unittest
import uuid
from datetime import datetime
from typing import Any, cast

from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from prisma.enums import OrderStatus

from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token
from local_db_guard import require_local_database
from money_fixtures import paise_rows


def setUpModule():
    # Writes real rows: refuse anything but a local database (see local_db_guard).
    require_local_database()


class TestReviewQuoteRows(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Each test runs on its own event loop; drop a connection made on the
        # previous one before connecting again.
        if db.is_connected():
            try:
                await db.disconnect()
            except Exception:
                pass
        await db.connect()

        tag = uuid.uuid4().hex[:10]
        self.ids: dict = {"lines": [], "orders": [], "users": [], "customers": []}
        self.buyer = await db.user.create(data={
            "id": str(uuid.uuid4()), "email": f"buyer_{tag}@example.com",
            "role": "customer", "name": "Buyer Name", "company": "Buyer Co",
        })
        staff = await db.user.create(data={
            "id": str(uuid.uuid4()), "email": f"staff_{tag}@example.com", "role": "internal", "passwordHash": "test-hash-not-a-real-password", "name": "Staff",
        })
        self.ids["users"] += [self.buyer.id, staff.id]
        self.headers = {"Authorization": f"Bearer {create_access_token(data={'sub': staff.id, 'role': 'internal'})}"}
        customer = await db.customer.create(data={
            "id": str(uuid.uuid4()), "email": self.buyer.email, "name": "Buyer Name", "company": "Buyer Co",
        })
        self.ids["customers"].append(customer.id)
        self.customer_id = customer.id

    async def _order(self) -> str:
        order_id = str(uuid.uuid4())
        await db.order.create(data=paise_rows(cast(Any, {
            "id": order_id, "orderNumber": f"FW-T433-{uuid.uuid4().hex[:8]}",
            "userId": self.buyer.id, "status": OrderStatus.placed, "reviewBeforePayment": True,
            "deliveryMethod": "standard", "deliveryCost": 40.0, "estimatedDays": 7, "paymentMethod": "pay_later",
            "subtotal": 429.92, "taxAmount": 77.39, "totalAmount": 547.31,
        })))
        self.ids["orders"].append(order_id)
        return order_id

    async def _line(self, order_id: str, price: float, *, sent: bool, group: str | None = None) -> str:
        data: dict = {
            "id": str(uuid.uuid4()), "order": {"connect": {"id": order_id}},
            "quantity": 1, "calculatedPrice": price, "taxAmount": round(price * 0.18, 2), "shippingPrice": 0.0,
            "createdAt": datetime.utcnow(),
        }
        if sent:
            # What staff's quote looks like: their customer, a group, sent.
            data.update(status="sent", sentAt=datetime.utcnow(), quoteGroupId=group,
                        customer={"connect": {"id": self.customer_id}})
        else:
            # The customer's own self-serve price, accepted when they submitted.
            data.update(status="accepted")
        line = await db.quotelineitem.create(data=paise_rows(cast(Any, data)))
        self.ids["lines"].append(line.id)
        return line.id

    async def asyncTearDown(self):
        for model, key in ((db.quotelineitem, "lines"), (db.order, "orders"),
                           (db.customer, "customers"), (db.user, "users")):
            for row_id in self.ids[key]:
                try:
                    await model.delete(where={"id": row_id})
                except Exception:
                    pass
        # Leave no connection bound to this test's loop for the next suite.
        await db.disconnect()

    async def _list(self, order_id: str) -> list:
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            r = await ac.get(f"/api/quotes/?order_id={order_id}", headers=self.headers)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["quotes"]

    async def test_list_tells_staff_quote_from_customer_prices(self):
        order_id = await self._order()
        own = await self._line(order_id, 200.0, sent=False)
        group = str(uuid.uuid4())
        await self._line(order_id, 184.46, sent=True, group=group)
        await self._line(order_id, 306.17, sent=True, group=group)

        lines = {line["id"]: line for line in await self._list(order_id)}

        self.assertEqual(len(lines), 3)
        for line in lines.values():
            self.assertEqual(line["order"]["reviewStage"], "quote_sent")
            self.assertEqual(line["order"]["status"], "placed")
        self.assertIsNone(lines[own]["sentAt"])
        self.assertTrue(all(l["sentAt"] for i, l in lines.items() if i != own))
        # The customer's own line names the order's customer, not "—".
        self.assertEqual(lines[own]["customer"]["name"], "Buyer Name")

    async def test_unquoted_order_needs_a_quote(self):
        order_id = await self._order()
        await self._line(order_id, 200.0, sent=False)

        (line,) = await self._list(order_id)

        self.assertEqual(line["order"]["reviewStage"], "needs_quote")

    async def test_quote_total_includes_the_orders_delivery(self):
        order_id = await self._order()
        group = str(uuid.uuid4())
        await self._line(order_id, 184.46, sent=True, group=group)
        await self._line(order_id, 306.17, sent=True, group=group)

        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            r = await ac.get(f"/api/quotes/groups/{group}", headers=self.headers)

        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["subtotal"], 490.63)
        self.assertEqual(body["shippingPrice"], 40.0)
        self.assertEqual(len(body["items"]), 2)

    async def test_quote_tax_is_the_orders_tax(self):
        # Per-line rounded GST adds up to 18.01 + 18.01 = 36.02; the order
        # charges GST on the subtotal, rounded once: 200.06 x 18% = 36.01.
        order_id = await self._order()
        group = str(uuid.uuid4())
        await self._line(order_id, 100.03, sent=True, group=group)
        await self._line(order_id, 100.03, sent=True, group=group)

        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            r = await ac.get(f"/api/quotes/groups/{group}", headers=self.headers)

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["taxAmount"], 36.01)


if __name__ == "__main__":
    unittest.main()
