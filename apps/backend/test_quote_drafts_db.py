"""Staff quote drafts for a customer's order (2026-10-26, FW-1A139B59292).

Saving a draft used to re-price the customer's order on the spot, and every
save (Save as Draft twice, or a draft then Save & Send) left another quote
behind. A draft is now staff's work in progress: the order follows a quote
once it is sent or accepted, and each save replaces the order's last unsent
staff draft. Runs against a local Postgres only (local_db_guard).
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
from app.api.routes.quotes import _sync_order_pricing_from_quotes
from local_db_guard import require_local_database
from money_fixtures import paise_rows

FILE = "https://api.example.com/api/files/quote/" + "ab" * 32 + ".stl"


def setUpModule():
    require_local_database()


class StaffDrafts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if db.is_connected():
            try:
                await db.disconnect()
            except Exception:
                pass
        await db.connect()
        tag = uuid.uuid4().hex[:10]
        self.staff = await db.user.create(data={"id": str(uuid.uuid4()), "email": f"staff_{tag}@example.com",
                                                "role": "internal", "passwordHash": "test-hash-not-a-real-password", "name": "Ravi"})
        self.h = {"Authorization": f"Bearer {create_access_token(data={'sub': self.staff.id, 'role': 'internal'})}"}
        self.customer = await db.customer.create(data={"name": "Asha", "email": f"asha_{tag}@example.com"})
        self.order_id = str(uuid.uuid4())
        await db.order.create(data=paise_rows(cast(Any, {
            "id": self.order_id, "orderNumber": f"FW-D-{tag}", "status": OrderStatus.placed,
            "reviewBeforePayment": True, "deliveryMethod": "pickup", "deliveryCost": 0.0, "estimatedDays": 3,
            "paymentMethod": "pay_later", "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0,
            "customer": {"connect": {"id": self.customer.id}},
        })))
        self.upload = await db.uploadedfile.create(data=cast(Any, {
            "originalName": "part.stl", "fileUrl": FILE, "fileSizeBytes": 1, "fileType": "stl",
            "geometryHash": "ab" * 32, "volumeMm3": 118300.0,
            "boundingBoxX": 224.0, "boundingBoxY": 80.0, "boundingBoxZ": 35.0,
        }))
        # The customer's own priced line, accepted when they placed the order.
        self.customer_line = await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "calculatedPrice": 100.0, "quantity": 1, "status": "accepted", "folderPath": FILE,
            "order": {"connect": {"id": self.order_id}},
            "uploadedFile": {"connect": {"id": self.upload.id}},
        })))
        self.item = await db.orderitem.create(data=paise_rows(cast(Any, {
            "quantity": 1, "unitPrice": 100.0, "totalPrice": 100.0, "fileName": "part.stl", "folderPath": FILE,
            "order": {"connect": {"id": self.order_id}}, "quoteLine": {"connect": {"id": self.customer_line.id}},
        })))

    async def asyncTearDown(self):
        await db.orderitem.delete_many(where={"orderId": self.order_id})
        await db.quotelineitem.delete_many(where={"orderId": self.order_id})
        await db.order.delete(where={"id": self.order_id})
        await db.uploadedfile.delete(where={"id": self.upload.id})
        await db.customer.delete(where={"id": self.customer.id})
        await db.user.delete(where={"id": self.staff.id})
        await db.disconnect()

    async def _save_draft(self, c, price):
        r = await c.post("/api/quotes/", headers=self.h, json=[{
            "orderId": self.order_id, "status": "draft", "quantity": 1, "folderPath": FILE,
            "calculatedPrice": price, "configJson": {"priceSource": "manual"},
        }])
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["items"][0]

    async def test_slice_figures_with_decimals_are_saved_not_refused(self):
        # A print time of 10387.4 s made the server refuse the whole quote (422)
        # on Save & Send (2026-10-26).
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            r = await c.post("/api/quotes/", headers=self.h, json=[{
                "orderId": self.order_id, "quantity": 1, "folderPath": FILE, "calculatedPrice": 1994.87,
                "printTimeSeconds": 10387.4, "layers": 539.0, "filamentGrams": 100.3,
            }])
        self.assertEqual(r.status_code, 201, r.text)
        line = await db.quotelineitem.find_unique(where={"id": r.json()["items"][0]["id"]})
        self.assertEqual((line.printTimeSeconds, line.layers), (10387, 539))

    async def test_a_hand_price_is_saved_without_an_engine_snapshot(self):
        # Kept from the part's earlier automatic price, the snapshot is what an
        # order made from the quote would charge, not the price staff typed.
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            r = await c.post("/api/quotes/", headers=self.h, json=[
                {"orderId": self.order_id, "quantity": 1, "folderPath": FILE, "calculatedPrice": 1233.0,
                 "configJson": {"priceSource": "manual"}, "engineSnapshotJson": {"total_price": 1478.35}},
                {"orderId": self.order_id, "quantity": 1, "folderPath": FILE, "calculatedPrice": 1478.35,
                 "configJson": {"priceSource": "slice"}, "engineSnapshotJson": {"total_price": 1478.35}},
            ])
        self.assertEqual(r.status_code, 201, r.text)
        hand, sliced = [await db.quotelineitem.find_unique(where={"id": i["id"]}) for i in r.json()["items"]]
        self.assertIsNone(hand.engineSnapshotJson)
        self.assertEqual(sliced.engineSnapshotJson, {"total_price": 1478.35})

    async def test_the_order_carries_each_parts_measured_size(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            order = (await c.get(f"/api/customers/orders/{self.order_id}", headers=self.h)).json()
        upload = order["items"][0]["quoteLine"]["uploadedFile"]
        self.assertEqual((upload["volumeMm3"], upload["boundingBoxX"]), (118300.0, 224.0))

    async def test_a_draft_leaves_the_customers_order_alone(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            await self._save_draft(c, 150.0)
        order = await db.order.find_unique(where={"id": self.order_id})
        item = await db.orderitem.find_unique(where={"id": self.item.id})
        self.assertEqual((order.subtotal, order.totalAmount), (100.0, 118.0))
        self.assertEqual((item.unitPrice, item.quoteLineId), (100.0, self.customer_line.id))

    async def test_saving_again_replaces_the_last_unsent_draft(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            first = await self._save_draft(c, 150.0)
            second = await self._save_draft(c, 160.0)
            listed = (await c.get(f"/api/quotes/?order_id={self.order_id}", headers=self.h)).json()
        lines = {line.id: line for line in await db.quotelineitem.find_many(where={"orderId": self.order_id})}
        self.assertEqual(str(lines[first["id"]].status), "cancelled")
        self.assertEqual(str(lines[second["id"]].status), "draft")
        self.assertEqual(str(lines[self.customer_line.id].status), "accepted")  # the customer's own line
        ids = {row["id"] for row in listed["quotes"]}
        self.assertIn(second["id"], ids)
        self.assertNotIn(first["id"], ids)

    async def test_a_sent_quote_is_not_replaced_by_a_new_draft(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            sent = await self._save_draft(c, 150.0)
            r = await c.post(f"/api/quotes/groups/{sent['quoteGroupId']}/send", headers=self.h)
            self.assertEqual(r.status_code, 200, r.text)
            await self._save_draft(c, 170.0)
        line = await db.quotelineitem.find_unique(where={"id": sent["id"]})
        self.assertEqual(str(line.status), "sent")

    async def test_the_order_never_follows_a_draft(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            await self._save_draft(c, 999.0)  # the newest line for the file, but a draft
        await _sync_order_pricing_from_quotes(self.order_id)
        order = await db.order.find_unique(where={"id": self.order_id})
        self.assertEqual(order.subtotal, 100.0)


if __name__ == "__main__":
    unittest.main()
