"""
GET /api/quotes/ — lean list projection regression test.
==========================================================
Moved off db.quotelineitem.find_many() (raw SQL instead) 2026-09-01
because the generated Prisma Python client has no `select` support --
find_many() always pulls every scalar column, including
slicerJson/dfmAnalysisJson/configJson/engineSnapshotJson, for a list view
that only ever renders ~10 lean fields. Real production data measured
dfmAnalysisJson averaging ~8.8KB/row. This test creates a row carrying a
large dfmAnalysisJson blob and asserts the list response never contains
it, alongside the normal shape/filter/pagination behavior a hand-written
raw query is easy to get subtly wrong on.
"""

import unittest
import uuid
from datetime import datetime, timedelta
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token
from prisma import Json


from local_db_guard import connect_fresh, require_local_database


def setUpModule():
    # Writes real rows: refuse anything but a local database (see local_db_guard).
    require_local_database()


class TestQuotesList(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await connect_fresh(db)
        self.customer = await db.customer.create(data={
            "id": str(uuid.uuid4()),
            "email": f"test_{uuid.uuid4()}@example.com",
            "name": "Test Customer",
            "company": "Acme Widgets",
        })
        self.staff_user = await db.user.create(data={
            "id": str(uuid.uuid4()), "email": f"staff_{uuid.uuid4()}@example.com",
            "role": "internal", "passwordHash": "test-hash-not-a-real-password", "name": "Staff User",
        })
        self.staff_token = create_access_token(data={"sub": self.staff_user.id, "role": "internal"})

        # A deliberately large blob -- the whole point of this test is
        # confirming it never crosses the wire in the list response.
        big_blob = {"checks": [{"name": f"check-{i}", "detail": "x" * 200} for i in range(50)]}

        self.quote_item = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "status": "sent",
            "quantity": 3,
            "calculatedPrice": 250.5,
            "taxAmount": 45.09,
            "shippingPrice": 40.0,
            "createdAt": datetime.utcnow(),
            "dfmAnalysisJson": Json(big_blob),
        })
        # A second, older row -- used to confirm ordering (newest first).
        # Sent, so it's a real staff quote: since 2026-10-08 the list hides a
        # lone self-serve draft (no order/project, never sent) by default.
        self.older_item = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "status": "sent",
            "sentAt": datetime.utcnow() - timedelta(days=1),
            "quantity": 1,
            "calculatedPrice": 10.0,
            "createdAt": datetime.utcnow() - timedelta(days=1),
        })
        # A customer's own Calculate result that never went anywhere.
        self.self_serve_draft = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "status": "draft",
            "quantity": 1,
            "calculatedPrice": 5.0,
            "createdAt": datetime.utcnow() - timedelta(days=2),
        })
        self.extra_quote_ids = []
        self.extra_order_ids = []

    async def asyncTearDown(self):
        for item_id in (*self.extra_quote_ids, self.quote_item.id, self.older_item.id, self.self_serve_draft.id):
            try:
                await db.quotelineitem.delete(where={"id": item_id})
            except Exception:
                pass
        for oid in self.extra_order_ids:
            try:
                await db.order.delete(where={"id": oid})
            except Exception:
                pass
        try:
            await db.customer.delete(where={"id": self.customer.id})
            await db.user.delete(where={"id": self.staff_user.id})
        except Exception:
            pass
        if db.is_connected():
            await db.disconnect()

    async def test_list_shape_and_never_leaks_heavy_json_blobs(self):
        headers = {"Authorization": f"Bearer {self.staff_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.get(
                "/api/quotes/",
                headers=headers,
                params={"customer_id": self.customer.id},
            )
            self.assertEqual(resp.status_code, 200, msg=resp.text)
            body = resp.json()

        raw_text = resp.text
        # The actual leak this fix closes: the blob's own content must
        # never appear in the response body at all.
        self.assertNotIn("check-0", raw_text)
        self.assertNotIn("dfmAnalysisJson", raw_text)

        self.assertEqual(body["total"], 2)
        quotes = body["quotes"]
        self.assertEqual(len(quotes), 2)

        # Newest first.
        self.assertEqual(quotes[0]["id"], self.quote_item.id)
        self.assertEqual(quotes[1]["id"], self.older_item.id)

        newest = quotes[0]
        self.assertEqual(newest["calculatedPrice"], 250.5)
        self.assertEqual(newest["taxAmount"], 45.09)
        self.assertEqual(newest["shippingPrice"], 40.0)
        self.assertEqual(newest["quantity"], 3)
        self.assertIsNone(newest["orderId"])
        self.assertIsNone(newest["order"])
        self.assertIsNone(newest["project"])
        self.assertIsNone(newest["material"])
        self.assertEqual(newest["customer"], {
            "name": "Test Customer", "company": "Acme Widgets", "email": self.customer.email,
        })

    async def test_pagination_and_project_filter_are_respected(self):
        headers = {"Authorization": f"Bearer {self.staff_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.get(
                "/api/quotes/",
                headers=headers,
                params={"customer_id": self.customer.id, "limit": 1, "offset": 0},
            )
            self.assertEqual(resp.status_code, 200, msg=resp.text)
            body = resp.json()
            self.assertEqual(len(body["quotes"]), 1)
            self.assertEqual(body["total"], 2)  # total ignores limit
            self.assertEqual(body["quotes"][0]["id"], self.quote_item.id)

            # A project_id that matches nothing must return an empty list,
            # not accidentally ignore the filter.
            resp2 = await ac.get(
                "/api/quotes/",
                headers=headers,
                params={"project_id": str(uuid.uuid4())},
            )
            self.assertEqual(resp2.json()["quotes"], [])

    async def test_lone_self_serve_drafts_are_hidden_unless_asked_for(self):
        headers = {"Authorization": f"Bearer {self.staff_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            default = (await ac.get("/api/quotes/", headers=headers, params={"customer_id": self.customer.id})).json()
            everything = (await ac.get("/api/quotes/", headers=headers,
                                       params={"customer_id": self.customer.id, "includeSelfServeDrafts": "true"})).json()
        self.assertNotIn(self.self_serve_draft.id, [q["id"] for q in default["quotes"]])
        self.assertEqual(everything["total"], 3)
        self.assertIn(self.self_serve_draft.id, [q["id"] for q in everything["quotes"]])

    async def test_excludes_quote_lines_for_model_confirmed_orders_even_with_self_serve_drafts(self):
        draft_order = await db.order.create(data={
            "id": str(uuid.uuid4()),
            "orderNumber": f"FW-DRAFT-{uuid.uuid4().hex[:6]}",
            "customerId": self.customer.id,
            "status": "model_confirmed",
            "deliveryMethod": "pickup",
            "deliveryCost": 0.0,
            "estimatedDays": 3,
            "paymentMethod": "pay_later",
            "subtotal": 100.0,
            "taxAmount": 18.0,
            "totalAmount": 118.0,
        })
        placed_order = await db.order.create(data={
            "id": str(uuid.uuid4()),
            "orderNumber": f"FW-PLACED-{uuid.uuid4().hex[:6]}",
            "customerId": self.customer.id,
            "status": "placed",
            "deliveryMethod": "pickup",
            "deliveryCost": 0.0,
            "estimatedDays": 3,
            "paymentMethod": "pay_later",
            "subtotal": 200.0,
            "taxAmount": 36.0,
            "totalAmount": 236.0,
        })
        self.extra_order_ids.extend([draft_order.id, placed_order.id])

        draft_line = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "order": {"connect": {"id": draft_order.id}},
            "status": "accepted",
            "quantity": 1,
            "calculatedPrice": 100.0,
        })
        placed_line = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "order": {"connect": {"id": placed_order.id}},
            "status": "accepted",
            "quantity": 1,
            "calculatedPrice": 200.0,
        })
        self.extra_quote_ids.extend([draft_line.id, placed_line.id])

        headers = {"Authorization": f"Bearer {self.staff_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            default_body = (
                await ac.get("/api/quotes/", headers=headers, params={"customer_id": self.customer.id})
            ).json()
            with_drafts_body = (
                await ac.get(
                    "/api/quotes/",
                    headers=headers,
                    params={"customer_id": self.customer.id, "includeSelfServeDrafts": "true"},
                )
            ).json()

        default_ids = [q["id"] for q in default_body["quotes"]]
        self.assertNotIn(draft_line.id, default_ids)
        self.assertIn(placed_line.id, default_ids)
        self.assertIn(self.quote_item.id, default_ids)
        self.assertEqual(default_body["total"], 3)
        self.assertEqual(len(default_ids), 3)

        with_drafts_ids = [q["id"] for q in with_drafts_body["quotes"]]
        self.assertNotIn(draft_line.id, with_drafts_ids)
        self.assertIn(placed_line.id, with_drafts_ids)
        self.assertIn(self.self_serve_draft.id, with_drafts_ids)
        self.assertEqual(with_drafts_body["total"], 4)
        self.assertEqual(len(with_drafts_ids), 4)


if __name__ == "__main__":
    unittest.main()
