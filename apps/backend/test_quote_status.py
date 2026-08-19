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

        # 2. Test non-owner is forbidden
        headers_other = {"Authorization": f"Bearer {self.other_token}"}
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.patch(f"/api/quotes/{self.quote_item.id}/status", headers=headers_other, json={"status": "accepted"})
            self.assertEqual(resp.status_code, 403, msg=f"non-owner should be forbidden, got {resp.status_code}, body={resp.text}")
