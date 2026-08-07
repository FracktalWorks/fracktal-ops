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
        # create a test user and linked customer, then a quote_line_item owned by that customer
        self.user = await db.user.create(data={"id": str(uuid.uuid4()), "email": "test@example.com", "role": "customer"})
        self.customer = await db.customer.create(data={"id": str(uuid.uuid4()), "email": "test@example.com", "userId": self.user.id})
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
        self.other_user = await db.user.create(data={"id": str(uuid.uuid4()), "email": "other@example.com", "role": "customer"})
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

    async def test_accept_quote_as_owner(self):
        headers = {"Authorization": f"Bearer {self.owner_token}"}
        async with AsyncClient(app=app, base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.patch(f"/api/quotes/{self.quote_item.id}/status", headers=headers, json={"status": "accepted"})
            self.assertIn(resp.status_code, (200, 201), msg=f"expected success but got {resp.status_code}, body={resp.text}")

    async def test_accept_quote_as_non_owner_forbidden(self):
        headers = {"Authorization": f"Bearer {self.other_token}"}
        async with AsyncClient(app=app, base_url="http://test", transport=ASGITransport(app)) as ac:
            resp = await ac.patch(f"/api/quotes/{self.quote_item.id}/status", headers=headers, json={"status": "accepted"})
            self.assertEqual(resp.status_code, 403, msg=f"non-owner should be forbidden, got {resp.status_code}, body={resp.text}")
