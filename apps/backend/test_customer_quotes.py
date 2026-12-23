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
from typing import cast, Any
from datetime import datetime, timedelta
from httpx import AsyncClient, ASGITransport
from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token
from prisma.enums import QuoteStatus, OrderStatus

from local_db_guard import connect_fresh, require_local_database
from money_fixtures import paise_rows


def setUpModule():
    # Writes real rows: refuse anything but a local database (see local_db_guard).
    require_local_database()


class TestCustomerQuotesList(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await connect_fresh(db)

        self.email = f"quote_owner_{uuid.uuid4()}@example.com"
        self.other_email = f"other_customer_{uuid.uuid4()}@example.com"

        self.user = await db.user.create(data=cast(Any, {
            "id": str(uuid.uuid4()), "email": self.email,
            "role": "customer", "name": "Quote Owner",
        }))
        self.token = create_access_token(data={"sub": self.user.id, "role": "customer"})

        self.customer = await db.customer.create(data=cast(Any, {
            "id": str(uuid.uuid4()), "email": self.email, "name": "Quote Owner",
        }))
        self.other_customer = await db.customer.create(data=cast(Any, {
            "id": str(uuid.uuid4()), "email": self.other_email, "name": "Someone Else",
        }))

        self.project = await db.project.create(data=cast(Any, {
            "id": str(uuid.uuid4()), "name": "My Project",
            "userId": self.user.id, "status": "in_review",
        }))

        now = datetime.utcnow()

        # Owned, customer-email-matched, "sent" -- must appear.
        self.sent_quote = await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "id": str(uuid.uuid4()), "customerId": self.customer.id,
            "status": QuoteStatus.sent, "quantity": 2, "calculatedPrice": 500.0,
            "taxAmount": 90.0, "shippingPrice": 50.0, "createdAt": now,
            "materialCost": 200.0, "internalNotes": "do not leak this",
            "sentAt": now, "sentById": self.user.id
        })))
        # Owned via Project.userId instead of Customer, "accepted" -- must appear.
        self.project_quote = await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "id": str(uuid.uuid4()), "projectId": self.project.id,
            "status": QuoteStatus.accepted, "quantity": 1, "calculatedPrice": 120.0,
            "taxAmount": 21.6, "shippingPrice": 0.0, "createdAt": now - timedelta(hours=1),
            "sentAt": now - timedelta(hours=1), "sentById": self.user.id
        })))
        # Owned, but still "draft" -- must NOT appear (never a customer-visible state).
        self.draft_quote = await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "id": str(uuid.uuid4()), "customerId": self.customer.id,
            "status": QuoteStatus.draft, "quantity": 1, "calculatedPrice": 10.0, "createdAt": now,
        })))
        # A different customer's "sent" quote -- must NOT appear (isolation).
        self.other_quote = await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "id": str(uuid.uuid4()), "customerId": self.other_customer.id,
            "status": QuoteStatus.sent, "quantity": 1, "calculatedPrice": 999.0, "createdAt": now,
            "sentAt": now, "sentById": self.user.id
        })))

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
        except Exception:
            pass
        try:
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
        await db.order.create(data=paise_rows(cast(Any, {
            "id": order_id,
            "orderNumber": f"FW-TEST-{int(datetime.utcnow().timestamp()*1000)}",
            "userId": self.user.id,
            "customerId": self.customer.id,
            "status": OrderStatus.placed,
            "deliveryMethod": "standard",
            "deliveryCost": 50.0,
            "estimatedDays": 5,
            "paymentMethod": "card",
            "subtotal": 100.0,
            "taxAmount": 18.0,
            "totalAmount": 168.0,
        })))

        # 2. Create a quote line linked to that order with updated price 350.0
        quote_id = str(uuid.uuid4())
        await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "id": quote_id,
            "orderId": order_id,
            "status": QuoteStatus.sent,
            "quantity": 1,
            "calculatedPrice": 350.0,
            "taxAmount": 63.0,
            "shippingPrice": 50.0,
            "sentAt": datetime.utcnow(),
            "sentById": self.user.id
        })))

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

            # 5. Order should advance from 'placed' to 'quote_approved' (#321), and totals should sync
            updated_order = await db.order.find_unique(where={"id": order_id})
            assert updated_order is not None
            self.assertIsNotNone(updated_order)
            self.assertEqual(updated_order.status, "quote_approved")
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

    async def test_self_checkout_order_does_not_appear_in_my_quotes(self):
        """
        A QuoteLineItem consumed by a direct self-checkout (no staff involvement)
        must never appear under My Quotes. Root cause: create_order_from_quote_lines
        sets status="accepted" on every line; the fix is sentAt=null means not sent.
        """
        # Create a self-checkout line: owned by this customer but sentAt=NULL
        self_checkout_line = await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "id": str(uuid.uuid4()),
            "customerId": self.customer.id,
            "status": QuoteStatus.accepted,   # set by create_order_from_quote_lines
            "quantity": 1,
            "calculatedPrice": 300.0,
            "taxAmount": 0.0,       # self-checkout lines have no GST on the line
            # sentAt deliberately left NULL — no staff send ever happened
        })))
        try:
            headers = {"Authorization": f"Bearer {self.token}"}
            async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                resp = await ac.get("/api/customers/quotes", headers=headers)
            self.assertEqual(resp.status_code, 200)
            ids = {q["id"] for q in resp.json()["quotes"]}
            self.assertNotIn(
                self_checkout_line.id, ids,
                "A self-checkout line (sentAt=NULL) must never appear in My Quotes"
            )
        finally:
            await db.quotelineitem.delete(where={"id": self_checkout_line.id})

    async def test_staff_sent_quote_appears_with_tax_and_survives_accept(self):
        """
        A line where sentAt IS NOT NULL (staff explicitly sent it) must appear,
        must carry a real taxAmount, and must still appear after the customer
        accepts it (status becomes "accepted" but sentAt stays non-null).
        """
        sent_time = datetime.utcnow()
        staff_quote = await db.quotelineitem.create(data=paise_rows(cast(Any, {
            "id": str(uuid.uuid4()),
            "customerId": self.customer.id,
            "status": QuoteStatus.sent,
            "quantity": 1,
            "calculatedPrice": 250.64,
            "taxAmount": 45.12,   # GST pre-filled by InternalQuoteBuilder
            "shippingPrice": 40.0,
            "sentAt": sent_time,
            "sentById": self.user.id,  # simulates a staff user id
        })))
        try:
            headers = {"Authorization": f"Bearer {self.token}"}
            # 1. Quote is visible before accept
            async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                resp = await ac.get("/api/customers/quotes", headers=headers)
            self.assertEqual(resp.status_code, 200)
            quotes = {q["id"]: q for q in resp.json()["quotes"]}
            self.assertIn(staff_quote.id, quotes, "Staff-sent quote must appear")
            self.assertEqual(quotes[staff_quote.id]["taxAmount"], 45.12,
                             "GST must be visible on the staff-sent quote")
            # 2. Simulate accept (flip status, keep sentAt)
            await db.quotelineitem.update(
                where={"id": staff_quote.id},
                data={"status": QuoteStatus.accepted},
            )
            async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                resp2 = await ac.get("/api/customers/quotes", headers=headers)
            ids_after = {q["id"] for q in resp2.json()["quotes"]}
            self.assertIn(staff_quote.id, ids_after,
                          "Accepted staff quote must still appear (sentAt is not cleared)")
        finally:
            await db.quotelineitem.delete(where={"id": staff_quote.id})

    async def test_multi_file_order_is_quoted_and_accepted_as_one_quote(self):
        """#298 end to end, the real flow: the customer places an order, staff
        quote its two files (one with quantity 3) in one go and send them,
        the customer sees ONE quote (not one per file), and accepting it
        leaves the order at exactly the subtotal the quote page showed."""
        staff = await db.user.create(data=cast(Any, {
            "id": str(uuid.uuid4()), "email": f"staff_{uuid.uuid4()}@example.com",
            "role": "internal", "passwordHash": "test-hash-not-a-real-password", "name": "Staff",
        }))
        staff_headers = {"Authorization": f"Bearer {create_access_token(data={'sub': staff.id, 'role': 'internal'})}"}
        headers = {"Authorization": f"Bearer {self.token}"}
        order_id = str(uuid.uuid4())
        await db.order.create(data=paise_rows(cast(Any, {
            "id": order_id, "orderNumber": f"FW-TEST-{uuid.uuid4().hex[:10]}",
            "userId": self.user.id, "customerId": self.customer.id,
            "status": OrderStatus.placed, "deliveryMethod": "standard", "deliveryCost": 0.0,
            "estimatedDays": 5, "paymentMethod": "card",
            "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0,
        })))
        line_ids = []
        try:
            async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                r = await ac.post("/api/quotes/", headers=staff_headers, json=[
                    {"customerId": self.customer.id, "orderId": order_id, "calculatedPrice": 500.0, "quantity": 3, "shippingPrice": 40.0},
                    {"customerId": self.customer.id, "orderId": order_id, "calculatedPrice": 100.0, "quantity": 1, "shippingPrice": 40.0},
                ])
                self.assertEqual(r.status_code, 201, r.text)
                created = r.json()["items"]
                line_ids = [i["id"] for i in created]
                gids = {i["quoteGroupId"] for i in created}
                self.assertEqual(len(gids), 1, "one POST is one quote")
                gid = gids.pop()

                r = await ac.post(f"/api/quotes/groups/{gid}/send", headers=staff_headers)
                self.assertEqual(r.status_code, 200, r.text)

                r = await ac.get("/api/customers/quotes", headers=headers)
                cards = [q for q in r.json()["quotes"] if q["id"] == gid]
                self.assertEqual(len(cards), 1, "the two files show as ONE quote")
                self.assertEqual(cards[0]["calculatedPrice"] * cards[0]["quantity"], 1600.0)
                self.assertFalse({q["id"] for q in r.json()["quotes"]} & set(line_ids), "no per-file cards")

                r = await ac.get(f"/api/quotes/groups/{gid}", headers=headers)
                self.assertEqual(r.status_code, 200, r.text)
                page = r.json()
                self.assertEqual(page["subtotal"], 1600.0)
                self.assertEqual(len(page["items"]), 2)

                r = await ac.patch(f"/api/quotes/groups/{gid}/status", headers=headers, json={"status": "accepted"})
                self.assertEqual(r.status_code, 200, r.text)

            order = await db.order.find_unique(where={"id": order_id})
            assert order is not None
            self.assertEqual(order.subtotal, page["subtotal"], "the order charges what the quote page showed")
            self.assertEqual(await db.order.count(where={"userId": self.user.id}), 1, "still one order, not one per file")
        finally:
            for lid in line_ids:
                try:
                    await db.quotelineitem.delete(where={"id": lid})
                except Exception:
                    pass
            for cleanup in (db.orderitem.delete_many(where={"orderId": order_id}),
                            db.order.delete(where={"id": order_id}),
                            db.user.delete(where={"id": staff.id})):
                try:
                    await cleanup
                except Exception:
                    pass

if __name__ == "__main__":
    unittest.main()
