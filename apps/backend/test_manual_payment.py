"""
Payment before production (2026-10-23, FW-1A16767E387).

The order page offered Send to Production for an approved-but-unpaid review
order, then a browser alert said no. And any staff member could pick "Paid"
from the status menu, with no amount, reference or record of who, after
which the order went to production. Now the order says why it can't go yet,
"paid" is not in the menu, and staff record an offline payment instead.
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
from money_fixtures import paise_rows


def setUpModule():
    require_local_database()


class TestManualPayment(unittest.IsolatedAsyncioTestCase):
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
        self.order_id = str(uuid.uuid4())
        # A placed order always has its customer (checkout attaches one).
        self.customer = await db.customer.create(data={
            "name": "Pavan", "email": f"cust_{tag}@example.com", "phone": "9000000000",
            "address": "Peenya Phase 3", "city": "Bengaluru", "state": "Karnataka", "pincode": "560057"})
        await db.order.create(data=paise_rows(cast(Any, {
            "customer": {"connect": {"id": self.customer.id}},
            "id": self.order_id, "orderNumber": f"FW-P-{tag}", "status": OrderStatus.quote_approved,
            "reviewBeforePayment": True, "deliveryMethod": "standard", "deliveryCost": 40.0, "estimatedDays": 7,
            "paymentMethod": "pay_later", "subtotal": 490.63, "taxAmount": 88.31, "totalAmount": 618.94,
            "items": {"create": [{"quantity": 1, "unitPrice": 490.63, "totalPrice": 490.63, "fileName": "a.stl"}]},
        })))

    async def asyncTearDown(self):
        await db.activitylog.delete_many(where={"orderId": self.order_id})
        await db.payment.delete_many(where={"orderId": self.order_id})
        await db.orderitem.delete_many(where={"orderId": self.order_id})
        await db.order.delete(where={"id": self.order_id})
        await db.customer.delete(where={"id": self.customer.id})
        await db.user.delete(where={"id": self.staff.id})
        await db.disconnect()

    async def test_record_an_offline_payment_then_production_opens(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            detail = (await c.get(f"/api/customers/orders/{self.order_id}", headers=self.h)).json()
            self.assertIn("payment is confirmed", detail["productionBlockedReason"])
            self.assertNotIn("paid", detail["allowedNextStatuses"])

            r = await c.patch(f"/api/customers/orders/{self.order_id}/status", headers=self.h, json={"status": "paid"})
            self.assertEqual(r.status_code, 409, r.text)

            r = await c.post(f"/api/customers/orders/{self.order_id}/payments/manual", headers=self.h,
                             json={"method": "bank_transfer", "reference": "UTR123456", "amount": 578.94})
            self.assertEqual(r.status_code, 400, r.text)  # not the order total
            self.assertIn("doesn't match the order total", r.json()["detail"])

            r = await c.post(f"/api/customers/orders/{self.order_id}/payments/manual", headers=self.h,
                             json={"method": "bank_transfer", "reference": "UTR123456", "amount": 618.94})
            self.assertEqual(r.status_code, 200, r.text)

            detail = (await c.get(f"/api/customers/orders/{self.order_id}", headers=self.h)).json()
            self.assertEqual(detail["status"], "paid")
            self.assertIsNone(detail["productionBlockedReason"])
            self.assertEqual(detail["paymentRecord"]["reference"], "UTR123456")
            self.assertEqual(detail["paymentRecord"]["by"], "Ravi")
            self.assertEqual(detail["paymentRecord"]["amount"], 618.94)

            r = await c.post(f"/api/customers/orders/{self.order_id}/payments/manual", headers=self.h,
                             json={"method": "cash", "reference": "again", "amount": 618.94})
            self.assertEqual(r.status_code, 409, r.text)  # already paid

            # Sent: In Production, and the page no longer says it waits for
            # payment (it did, 2026-10-26: the rule read only the status).
            r = await c.post(f"/api/customers/orders/{self.order_id}/send-to-production", headers=self.h)
            self.assertEqual(r.status_code, 200, r.text)
            detail = (await c.get(f"/api/customers/orders/{self.order_id}", headers=self.h)).json()
            self.assertEqual(detail["status"], "in_production")
            self.assertIsNotNone(detail["sentToProductionAt"])
            self.assertIsNone(detail["productionBlockedReason"])

        (payment,) = await db.payment.find_many(where={"orderId": self.order_id})
        self.assertEqual((payment.gateway, payment.intentId, payment.amount, str(payment.status)),
                         ("manual:bank_transfer", "UTR123456", 61894, "succeeded"))
        log = await db.activitylog.find_first(where={"orderId": self.order_id, "action": "payment_recorded"})
        self.assertEqual(log.userId, self.staff.id)

    async def test_paid_then_moved_to_confirmed_can_still_be_sent(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            r = await c.post(f"/api/customers/orders/{self.order_id}/payments/manual", headers=self.h,
                             json={"method": "upi", "reference": "UTR000123421", "amount": 618.94})
            self.assertEqual(r.status_code, 200, r.text)
            r = await c.patch(f"/api/customers/orders/{self.order_id}/status", headers=self.h, json={"status": "confirmed"})
            self.assertEqual(r.status_code, 200, r.text)
            detail = (await c.get(f"/api/customers/orders/{self.order_id}", headers=self.h)).json()
            self.assertIsNone(detail["productionBlockedReason"])
            r = await c.post(f"/api/customers/orders/{self.order_id}/send-to-production", headers=self.h)
            self.assertEqual(r.status_code, 200, r.text)

    async def test_unpaid_and_moved_on_still_waits_for_payment(self):
        await db.order.update(where={"id": self.order_id}, data={"status": cast(Any, "confirmed")})
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            detail = (await c.get(f"/api/customers/orders/{self.order_id}", headers=self.h)).json()
            self.assertIn("payment is confirmed", detail["productionBlockedReason"])
            r = await c.post(f"/api/customers/orders/{self.order_id}/send-to-production", headers=self.h)
            self.assertEqual(r.status_code, 400, r.text)

    async def test_recording_a_payment_sets_paid_at(self):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            r = await c.post(f"/api/customers/orders/{self.order_id}/payments/manual", headers=self.h,
                             json={"method": "bank_transfer", "reference": "UTR555000111", "amount": 618.94})
            self.assertEqual(r.status_code, 200, r.text)
            await c.patch(f"/api/customers/orders/{self.order_id}/status", headers=self.h, json={"status": "confirmed"})
            detail = (await c.get(f"/api/customers/orders/{self.order_id}", headers=self.h)).json()
        # Moved on from "paid", still paid (#449 H2).
        self.assertEqual(detail["status"], "confirmed")
        self.assertIsNotNone(detail["paidAt"])
        self.assertIsNone(detail["productionBlockedReason"])

    async def test_one_reference_cannot_pay_two_orders(self):
        # #449 M5: the same UTR on a second order, whatever method or case.
        other_id = str(uuid.uuid4())
        await db.order.create(data=cast(Any, {
            "customer": {"connect": {"id": self.customer.id}},
            "id": other_id, "orderNumber": f"FW-Q-{other_id[:8]}", "status": OrderStatus.quote_approved,
            "reviewBeforePayment": True, "deliveryMethod": "standard", "deliveryCost": 40.0, "estimatedDays": 7,
            "paymentMethod": "pay_later", "subtotal": 490.63, "taxAmount": 88.31, "totalAmount": 618.94,
        }))
        try:
            await self._pay_the_other_order_with_a_used_reference(other_id)
        finally:  # before asyncTearDown removes the customer this order points at
            await db.payment.delete_many(where={"orderId": other_id})
            await db.order.delete(where={"id": other_id})

    async def _pay_the_other_order_with_a_used_reference(self, other_id):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            r = await c.post(f"/api/customers/orders/{self.order_id}/payments/manual", headers=self.h,
                             json={"method": "bank_transfer", "reference": "UTR777000222", "amount": 618.94})
            self.assertEqual(r.status_code, 200, r.text)
            for method, ref in (("bank_transfer", "UTR777000222"), ("upi", "utr777000222")):
                r = await c.post(f"/api/customers/orders/{other_id}/payments/manual", headers=self.h,
                                 json={"method": method, "reference": ref, "amount": 618.94})
                self.assertEqual(r.status_code, 409, r.text)
                self.assertIn("on order FW-P-", r.json()["detail"])
        other = await db.order.find_unique(where={"id": other_id})
        self.assertIsNone(other.paidAt)
        self.assertEqual(str(other.status), "quote_approved")


if __name__ == "__main__":
    unittest.main()
