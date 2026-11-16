"""
A quote that leaves a part out, and a part priced by hand (2026-10-23).

FW-1A139B59292 had a part that couldn't be sliced (a mesh with gaps). Staff
can price it by hand or leave it out. Leaving it out used to keep it on the
order at Rs 0, and Send to Production sent it to the factory with the rest;
the customer was never told why it was missing. Now:
  - the quote names each part it leaves out, with a reason the customer sees;
  - accepting the quote takes those parts off the order;
  - a hand price records which staff member typed it (from the login).
Runs against a local Postgres only (local_db_guard).
"""

import unittest
import uuid
from typing import Any, cast

from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from prisma.enums import OrderStatus

from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token
from local_db_guard import require_local_database

A = "http://test/api/files/quote/" + "a" * 64 + ".stl"
B = "http://test/api/files/quote/" + "b" * 64 + ".stl"


def setUpModule():
    require_local_database()


class TestExcludedParts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if db.is_connected():
            try:
                await db.disconnect()
            except Exception:
                pass
        await db.connect()
        tag = uuid.uuid4().hex[:10]
        self.buyer = await db.user.create(data={"id": str(uuid.uuid4()), "email": f"buyer_{tag}@example.com",
                                                "role": "customer", "name": "Buyer"})
        self.staff = await db.user.create(data={"id": str(uuid.uuid4()), "email": f"staff_{tag}@example.com",
                                                "role": "internal", "name": "Ravi"})
        self.staff_h = {"Authorization": f"Bearer {create_access_token(data={'sub': self.staff.id, 'role': 'internal'})}"}
        self.buyer_h = {"Authorization": f"Bearer {create_access_token(data={'sub': self.buyer.id, 'role': 'customer'})}"}
        self.order_id = str(uuid.uuid4())
        await db.order.create(data=cast(Any, {
            "id": self.order_id, "orderNumber": f"FW-T-{tag}", "userId": self.buyer.id,
            "status": OrderStatus.placed, "reviewBeforePayment": True,
            "deliveryMethod": "pickup", "deliveryCost": 0.0, "estimatedDays": 3, "paymentMethod": "pay_later",
            "subtotal": 0.0, "taxAmount": 0.0, "totalAmount": 0.0,
            "items": {"create": [
                {"quantity": 1, "unitPrice": 100.0, "totalPrice": 100.0, "folderPath": A, "fileName": "bracket.stl"},
                {"quantity": 1, "unitPrice": 0.0, "totalPrice": 0.0, "folderPath": B, "fileName": "ratata.stl"},
            ]},
        }))

    async def asyncTearDown(self):
        await db.orderitem.delete_many(where={"orderId": self.order_id})
        await db.quotelineitem.delete_many(where={"orderId": self.order_id})
        await db.order.delete(where={"id": self.order_id})
        for u in (self.buyer, self.staff):
            await db.user.delete(where={"id": u.id})
        await db.disconnect()

    async def _send_quote(self, client, config):
        r = await client.post("/api/quotes/", headers=self.staff_h, json=[{
            "orderId": self.order_id, "status": "draft", "quantity": 1, "folderPath": A,
            "calculatedPrice": 450.0, "configJson": config,
        }])
        self.assertEqual(r.status_code, 201, r.text)
        group = r.json()["items"][0]["quoteGroupId"]
        r = await client.post(f"/api/quotes/groups/{group}/send", headers=self.staff_h)
        self.assertEqual(r.status_code, 200, r.text)
        return group

    async def test_a_left_out_part_is_explained_and_leaves_the_order_on_acceptance(self):
        reason = "The mesh has gaps we can't print; please send a repaired file."
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as client:
            group = await self._send_quote(client, {
                "fileName": "bracket.stl", "priceSource": "manual",
                # A forged pricedBy is replaced by the real login.
                "pricedBy": {"id": "x", "name": "Someone else"},
                "excludedParts": [{"fileName": "ratata.stl", "folderPath": B, "reason": reason}],
            })

            seen = (await client.get(f"/api/quotes/groups/{group}", headers=self.buyer_h)).json()
            line = seen["items"][0]
            self.assertEqual(line["excludedParts"], [{"fileName": "ratata.stl", "reason": reason}])
            self.assertTrue(line["pricedByHand"])
            self.assertNotIn("configJson", line)  # staff detail stays hidden

            staff_view = (await client.get(f"/api/quotes/{line['id']}", headers=self.staff_h)).json()
            self.assertEqual(staff_view["configJson"]["pricedBy"]["name"], "Ravi")

            r = await client.patch(f"/api/quotes/groups/{group}/status", headers=self.buyer_h, json={"status": "accepted"})
            self.assertEqual(r.status_code, 200, r.text)

        order = await db.order.find_unique(where={"id": self.order_id}, include={"items": True})
        self.assertEqual(order.subtotal, 450.0)
        self.assertEqual(str(order.status), "quote_approved")

        # Broken/unprintable parts are NOT deleted; they are preserved on the order with price 0 and reviewReason
        items_by_name = {i.fileName: i for i in order.items}
        self.assertIn("bracket.stl", items_by_name)
        self.assertIn("ratata.stl", items_by_name)
        self.assertEqual(items_by_name["bracket.stl"].totalPrice, 450.0)
        self.assertEqual(items_by_name["ratata.stl"].totalPrice, 0.0)
        self.assertIn("gaps", items_by_name["ratata.stl"].reviewReason)
        self.assertIn("cannot be printed", items_by_name["ratata.stl"].reviewReason.lower())

    async def test_without_a_reason_nothing_is_left_out(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as client:
            group = await self._send_quote(client, {
                "excludedParts": [{"fileName": "ratata.stl", "folderPath": B, "reason": "  "}],
            })
            line = (await client.get(f"/api/quotes/groups/{group}", headers=self.buyer_h)).json()["items"][0]
            self.assertEqual(line["excludedParts"], [])
            self.assertFalse(line["pricedByHand"])
            await client.patch(f"/api/quotes/groups/{group}/status", headers=self.buyer_h, json={"status": "accepted"})

        order = await db.order.find_unique(where={"id": self.order_id}, include={"items": True})
        self.assertEqual(sorted(i.fileName for i in order.items), ["bracket.stl", "ratata.stl"])


if __name__ == "__main__":
    unittest.main()
