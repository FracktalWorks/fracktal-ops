import unittest
from datetime import datetime
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token  # adjust import if path differs
import uuid

class TestQuoteStatus(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        if not db.is_connected():
            await db.connect()
        # User and Customer are deliberately decoupled (no FK between
        # them) -- ownership is matched by email at check time, so the
        # owning User and Customer share an email here (deliberately
        # differing only in case, to also exercise the case-insensitive
        # match) rather than via a stored userId link.
        shared_email = f"test_{uuid.uuid4()}@example.com"
        self.user = await db.user.create(data={"id": str(uuid.uuid4()), "email": shared_email.upper(), "role": "customer", "name": "Test User"})
        self.customer = await db.customer.create(data={"id": str(uuid.uuid4()), "email": shared_email, "name": "Test Customer"})
        self.quote_item = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "status": "sent",
            "quantity": 1,
            "calculatedPrice": 100.0,
            "createdAt": datetime.utcnow()
        })
        # token for owning user
        self.owner_token = create_access_token(data={"sub": self.user.id, "role": "customer"})
        # create another user/non-owner
        self.other_user = await db.user.create(data={"id": str(uuid.uuid4()), "email": f"other_{uuid.uuid4()}@example.com", "role": "customer", "name": "Other User"})
        self.other_token = create_access_token(data={"sub": self.other_user.id, "role": "customer"})
        # get_current_user re-fetches role from the DB rather than trusting
        # the JWT's role claim (see auth.py's require_role docstring) --
        # a real staff User row is required, a fabricated sub won't resolve.
        self.staff_user = await db.user.create(data={"id": str(uuid.uuid4()), "email": f"staff_{uuid.uuid4()}@example.com", "role": "internal", "name": "Staff User"})
        self.staff_token = create_access_token(data={"sub": self.staff_user.id, "role": "internal"})

    async def asyncTearDown(self):
        # cleanup created rows
        try:
            await db.quotelineitem.delete(where={"id": self.quote_item.id})
        except Exception:
            pass
        try:
            await db.customer.delete(where={"id": self.customer.id})
        except Exception:
            pass
        try:
            await db.user.delete(where={"id": self.user.id})
            await db.user.delete(where={"id": self.other_user.id})
            await db.user.delete(where={"id": self.staff_user.id})
        except Exception:
            pass
        if db.is_connected():
            await db.disconnect()

    async def test_quote_status_permissions(self):
        # 1. Test owner accepts quote
        headers_owner = {"Authorization": f"Bearer {self.owner_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.patch(f"/api/quotes/{self.quote_item.id}/status", headers=headers_owner, json={"status": "accepted"})
            self.assertIn(resp.status_code, (200, 201), msg=f"expected success but got {resp.status_code}, body={resp.text}")

        # Accepting must route through the payment gateway (pending_payment),
        # not the old "confirmed" default with no payment path -- see
        # docs/TEAM-TASKS.md's "no payment page for an accepted quote" fix.
        accepted = await db.quotelineitem.find_unique(where={"id": self.quote_item.id}, include={"order": True})
        self.assertIsNotNone(accepted.order, "accepting a quote must create/link a real Order")
        self.assertEqual(accepted.order.status, "pending_payment")
        self.assertEqual(accepted.order.paymentMethod, "card")
        await db.orderitem.delete_many(where={"orderId": accepted.order.id})
        await db.order.delete(where={"id": accepted.order.id})

        # 2. Test non-owner is forbidden
        headers_other = {"Authorization": f"Bearer {self.other_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.patch(f"/api/quotes/{self.quote_item.id}/status", headers=headers_other, json={"status": "accepted"})
            self.assertEqual(resp.status_code, 403, msg=f"non-owner should be forbidden, got {resp.status_code}, body={resp.text}")

    async def test_price_edit_after_send_reverts_to_draft(self):
        # A sent quote's price must not be silently changeable while a
        # customer could still act on the stale number -- editing a
        # price-affecting field while "sent" must revert it to "draft" so
        # /status's `item.status != "sent"` guard blocks any pending accept
        # until staff explicitly re-sends the revised quote.
        headers = {"Authorization": f"Bearer {self.staff_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.patch(
                f"/api/quotes/{self.quote_item.id}",
                headers=headers,
                json={"calculatedPrice": 250.0},
            )
            self.assertEqual(resp.status_code, 200, msg=resp.text)
            self.assertEqual(resp.json()["status"], "draft")

        reverted = await db.quotelineitem.find_unique(where={"id": self.quote_item.id})
        self.assertEqual(reverted.status, "draft")
        self.assertEqual(reverted.calculatedPrice, 250.0)

        # A now-stale accept attempt (as if a customer's already-open page
        # tried to accept the old "sent" quote) must fail, not silently
        # succeed at the revised price.
        headers_owner = {"Authorization": f"Bearer {self.owner_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.patch(f"/api/quotes/{self.quote_item.id}/status", headers=headers_owner, json={"status": "accepted"})
            self.assertEqual(resp.status_code, 400, msg=f"expected the stale accept to be rejected, got {resp.status_code}, body={resp.text}")

    async def test_price_edit_after_acceptance_is_blocked(self):
        headers = {"Authorization": f"Bearer {self.staff_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.patch(f"/api/quotes/{self.quote_item.id}/status", headers=headers, json={"status": "accepted"})
            self.assertIn(resp.status_code, (200, 201), msg=resp.text)

        accepted = await db.quotelineitem.find_unique(where={"id": self.quote_item.id}, include={"order": True})
        try:
            async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                resp = await ac.patch(
                    f"/api/quotes/{self.quote_item.id}",
                    headers=headers,
                    json={"calculatedPrice": 999.0},
                )
                self.assertEqual(resp.status_code, 409, msg=f"expected price edit on an accepted quote to be locked, got {resp.status_code}, body={resp.text}")
        finally:
            if accepted.order:
                await db.orderitem.delete_many(where={"orderId": accepted.order.id})
                await db.order.delete(where={"id": accepted.order.id})

    async def test_quote_accept_preserves_engine_total_without_rounding_drift(self):
        from prisma import Json
        
        exact_total = 704639.08
        test_quote = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "status": "sent",
            "quantity": 508,
            "calculatedPrice": 1387.08,
            "engineSnapshotJson": Json({"total_price": exact_total}),
            "dfmScore": 90,
            "createdAt": datetime.utcnow()
        })
        
        try:
            headers_owner = {"Authorization": f"Bearer {self.owner_token}"}
            async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
                resp = await ac.patch(f"/api/quotes/{test_quote.id}/status", headers=headers_owner, json={"status": "accepted"})
                self.assertIn(resp.status_code, (200, 201), msg=f"expected success but got {resp.status_code}, body={resp.text}")

            accepted = await db.quotelineitem.find_unique(where={"id": test_quote.id}, include={"order": {"include": {"items": True}}})
            self.assertIsNotNone(accepted.order)
            
            order_item = next((item for item in accepted.order.items if item.quoteLineId == test_quote.id), None)
            self.assertIsNotNone(order_item)
            self.assertEqual(order_item.totalPrice, exact_total)
            
            self.assertEqual(accepted.order.subtotal, exact_total)
            
            tax = round(exact_total * 0.18, 2)
            expected_total_amount = round(exact_total + tax, 2)
            self.assertEqual(accepted.order.totalAmount, expected_total_amount)
        finally:
            # cleanup
            order_to_cleanup = await db.quotelineitem.find_unique(where={"id": test_quote.id}, include={"order": True})
            if order_to_cleanup and order_to_cleanup.order:
                await db.orderitem.delete_many(where={"orderId": order_to_cleanup.order.id})
                await db.order.delete(where={"id": order_to_cleanup.order.id})
            await db.quotelineitem.delete(where={"id": test_quote.id})
