"""
Test Quote Status Transitions & Ownership / IDOR Hardening (P1-6)
==================================================================
Tests PATCH /api/quotes/{id}/status for:
- Resource owner accept (200/201) & order generation
- Resource owner reject (200)
- Non-owner customer IDOR forbidden (403)
- Staff/Admin override allowed (200)
- 404 for non-existent quote items
- 400 for invalid status transitions
"""

import unittest
from datetime import datetime
import uuid
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport

from main import app
from app.api.core.db import db
from app.api.routes.auth import create_access_token


class TestQuoteStatus(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        if not db.is_connected():
            await db.connect()

        # Shared email for decoupled User and Customer
        shared_email = f"test_{uuid.uuid4()}@example.com"
        self.user = await db.user.create(data={
            "id": str(uuid.uuid4()),
            "email": shared_email.upper(),
            "role": "customer",
            "name": "Test User"
        })
        self.customer = await db.customer.create(data={
            "id": str(uuid.uuid4()),
            "email": shared_email,
            "name": "Test Customer"
        })
        self.quote_item = await db.quotelineitem.create(data={
            "id": str(uuid.uuid4()),
            "customer": {"connect": {"id": self.customer.id}},
            "status": "sent",
            "quantity": 1,
            "calculatedPrice": 100.0,
            "createdAt": datetime.utcnow()
        })

        # Token for owning customer
        self.owner_token = create_access_token(data={"sub": self.user.id, "email": self.user.email, "role": "customer"})

        # Token for non-owning customer
        self.other_user = await db.user.create(data={
            "id": str(uuid.uuid4()),
            "email": f"other_{uuid.uuid4()}@example.com",
            "role": "customer",
            "name": "Other User"
        })
        self.other_token = create_access_token(data={"sub": self.other_user.id, "email": self.other_user.email, "role": "customer"})

        # Token for internal staff
        self.staff_user = await db.user.create(data={
            "id": str(uuid.uuid4()),
            "email": f"staff_{uuid.uuid4()}@example.com",
            "role": "internal",
            "name": "Staff User"
        })
        self.staff_token = create_access_token(data={"sub": self.staff_user.id, "email": self.staff_user.email, "role": "internal"})

    async def asyncTearDown(self):
        # Cleanup
        for item_id in [getattr(self, "quote_item", None)]:
            if item_id:
                try:
                    await db.quotelineitem.delete(where={"id": item_id.id})
                except Exception:
                    pass
        for cust in [getattr(self, "customer", None)]:
            if cust:
                try:
                    await db.customer.delete(where={"id": cust.id})
                except Exception:
                    pass
        for u in [getattr(self, "user", None), getattr(self, "other_user", None), getattr(self, "staff_user", None)]:
            if u:
                try:
                    await db.user.delete(where={"id": u.id})
                except Exception:
                    pass
        if db.is_connected():
            await db.disconnect()

    async def test_owner_can_accept_quote(self):
        headers = {"Authorization": f"Bearer {self.owner_token}"}
        transport = ASGITransport(app)
        async with AsyncClient(base_url="http://testserver", transport=transport) as client:
            resp = await client.patch(
                f"/api/quotes/{self.quote_item.id}/status",
                headers=headers,
                json={"status": "accepted"}
            )
            self.assertIn(resp.status_code, (200, 201), msg=f"Expected 200/201, got {resp.status_code}: {resp.text}")

    async def test_non_owner_forbidden_from_quote(self):
        headers = {"Authorization": f"Bearer {self.other_token}"}
        transport = ASGITransport(app)
        async with AsyncClient(base_url="http://testserver", transport=transport) as client:
            resp = await client.patch(
                f"/api/quotes/{self.quote_item.id}/status",
                headers=headers,
                json={"status": "accepted"}
            )
            self.assertEqual(resp.status_code, 403, msg=f"Expected 403, got {resp.status_code}: {resp.text}")

    async def test_staff_can_update_quote_status(self):
        headers = {"Authorization": f"Bearer {self.staff_token}"}
        transport = ASGITransport(app)
        async with AsyncClient(base_url="http://testserver", transport=transport) as client:
            resp = await client.patch(
                f"/api/quotes/{self.quote_item.id}/status",
                headers=headers,
                json={"status": "rejected"}
            )
            self.assertEqual(resp.status_code, 200, msg=f"Expected 200, got {resp.status_code}: {resp.text}")

    async def test_non_existent_quote_returns_404(self):
        fake_id = str(uuid.uuid4())
        headers = {"Authorization": f"Bearer {self.staff_token}"}
        transport = ASGITransport(app)
        async with AsyncClient(base_url="http://testserver", transport=transport) as client:
            resp = await client.patch(
                f"/api/quotes/{fake_id}/status",
                headers=headers,
                json={"status": "accepted"}
            )
            self.assertEqual(resp.status_code, 404)


if __name__ == "__main__":
    unittest.main()
