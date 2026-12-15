"""
Staff mark a payment reconciliation flag resolved (#550).

A late or mismatched capture flags the order (`payment_reconciliation_required`)
and the staff order page shows a red banner. Nothing cleared it, even after
staff refunded the money in the gateway dashboard. Owner decision 2026-12-12:
staff mark it resolved with a note (who, when, note); the app moves no money.

No database: an in-memory activity log stands in for Prisma.
"""

import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from httpx import ASGITransport, AsyncClient

from main import app
from app.api.routes.auth import get_current_user
from app.services.payments import service


class FakeActivityLog:
    def __init__(self):
        self.rows: list[SimpleNamespace] = []
        self._clock = datetime(2026, 12, 12, tzinfo=timezone.utc)

    def _match(self, row, where):
        def eq(k, v):
            have = getattr(row, k, None)
            if k == "id" and isinstance(have, str) and isinstance(v, str):
                return have.lower() == v.lower()  # Postgres compares UUIDs, not text
            return have == v
        return all(eq(k, v) for k, v in where.items())

    async def find_many(self, where=None, order=None, **_):
        rows = [r for r in self.rows if self._match(r, where or {})]
        if order and order.get("createdAt") == "desc":
            rows = list(reversed(rows))
        return rows

    async def find_first(self, where=None, order=None, **_):
        rows = await self.find_many(where=where, order=order)
        return rows[0] if rows else None

    async def create(self, data):
        self._clock += timedelta(minutes=1)
        details = data.get("details")
        row = SimpleNamespace(
            id=str(uuid.uuid4()), orderId=data.get("orderId"), userId=data.get("userId"),
            action=data["action"], details=getattr(details, "data", details), createdAt=self._clock,
        )
        self.rows.append(row)
        return row


class FakeDb:
    def __init__(self):
        self.activitylog = FakeActivityLog()
        self.locked: list[str] = []

    async def query_raw(self, _sql, order_id):
        self.locked.append(order_id)
        return []

    def tx(self):
        db = self

        class _Tx:
            async def __aenter__(self):
                return db

            async def __aexit__(self, *exc):
                return False

        return _Tx()


ORDER_ID = str(uuid.uuid4())
PAYMENT = SimpleNamespace(id="pay-1", intentId="order_RZP1")


async def _flag(fake: FakeDb, payment=PAYMENT, order_id=ORDER_ID) -> str:
    created = await service._flag_payment_reconciliation(
        fake, order_id=order_id, payment=payment, gateway="razorpay",
        reason="late_capture_after_recall", instructions="Refund it in Razorpay.",
        order_status="placed", amount_paise=181000, expected_order_total_paise=177000,
    )
    assert created
    return fake.activitylog.rows[-1].id


class TestResolveService(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeDb()
        patcher = patch.object(service, "db", self.fake)
        patcher.start()
        self.addAsyncCleanup(patcher.stop)

    async def test_resolving_records_who_when_and_note(self):
        flag_id = await _flag(self.fake)
        (item,) = await service.get_payment_reconciliation(ORDER_ID, client=self.fake)
        self.assertIsNone(item["resolvedAt"])  # still needs action

        await service.resolve_payment_reconciliation(
            ORDER_ID, flag_id, note="Refunded ₹1,810 in Razorpay, rfnd_123", actor_id="u-1", actor_name="Ravi",
        )

        (item,) = await service.get_payment_reconciliation(ORDER_ID, client=self.fake)
        self.assertEqual(item["id"], flag_id)
        self.assertEqual(item["resolvedBy"], "Ravi")
        self.assertEqual(item["resolutionNote"], "Refunded ₹1,810 in Razorpay, rfnd_123")
        self.assertIsNotNone(item["resolvedAt"])
        resolution = self.fake.activitylog.rows[-1]
        self.assertEqual((resolution.action, resolution.userId), ("payment_reconciliation_resolved", "u-1"))
        self.assertEqual(resolution.details["paymentId"], "pay-1")
        self.assertEqual(self.fake.locked, [ORDER_ID])  # under the order lock

    async def test_resolved_payment_is_still_treated_as_flagged(self):
        """A resolved flag must not let the same capture be re-flagged or
        counted as paying the order: resolving records an outcome, it doesn't
        un-flag the money."""
        flag_id = await _flag(self.fake)
        await service.resolve_payment_reconciliation(ORDER_ID, flag_id, note="refunded", actor_id=None, actor_name="Ravi")
        self.assertEqual(await service._refund_flagged_payment_ids(self.fake, ORDER_ID), ["pay-1"])
        again = await service._flag_payment_reconciliation(
            self.fake, order_id=ORDER_ID, payment=PAYMENT, gateway="razorpay",
            reason="late_capture_after_recall", instructions="x", order_status="placed",
        )
        self.assertFalse(again)

    async def test_second_resolve_is_refused(self):
        flag_id = await _flag(self.fake)
        await service.resolve_payment_reconciliation(ORDER_ID, flag_id, note="refunded", actor_id=None, actor_name="A")
        with self.assertRaises(service.ReconciliationAlreadyResolved):
            await service.resolve_payment_reconciliation(ORDER_ID, flag_id, note="again", actor_id=None, actor_name="B")
        (item,) = await service.get_payment_reconciliation(ORDER_ID, client=self.fake)
        self.assertEqual((item["resolvedBy"], item["resolutionNote"]), ("A", "refunded"))

    async def test_upper_case_flag_id_resolves_the_same_flag(self):
        flag_id = await _flag(self.fake)
        await service.resolve_payment_reconciliation(ORDER_ID, flag_id.upper(), note="refunded", actor_id=None, actor_name="A")
        (item,) = await service.get_payment_reconciliation(ORDER_ID, client=self.fake)
        self.assertIsNotNone(item["resolvedAt"])
        with self.assertRaises(service.ReconciliationAlreadyResolved):
            await service.resolve_payment_reconciliation(ORDER_ID, flag_id, note="again", actor_id=None, actor_name="B")

    async def test_flag_of_another_order_or_unknown_id_is_not_found(self):
        flag_id = await _flag(self.fake)
        with self.assertRaises(service.ReconciliationFlagNotFound):
            await service.resolve_payment_reconciliation(str(uuid.uuid4()), flag_id, note="x" * 3, actor_id=None, actor_name="A")
        with self.assertRaises(service.ReconciliationFlagNotFound):
            await service.resolve_payment_reconciliation(ORDER_ID, str(uuid.uuid4()), note="x" * 3, actor_id=None, actor_name="A")

    async def test_only_the_resolved_flag_clears(self):
        first = await _flag(self.fake)
        await _flag(self.fake, payment=SimpleNamespace(id="pay-2", intentId="order_RZP2"))
        await service.resolve_payment_reconciliation(ORDER_ID, first, note="refunded", actor_id=None, actor_name="A")
        items = await service.get_payment_reconciliation(ORDER_ID, client=self.fake)
        state = {i["paymentId"]: i["resolvedAt"] is not None for i in items}
        self.assertEqual(state, {"pay-1": True, "pay-2": False})


class TestResolveRoute(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeDb()
        for target in ("app.services.payments.service.db", "app.api.routes.customer.db"):
            p = patch(target, self.fake)
            p.start()
            self.addAsyncCleanup(p.stop)
        self.user = {"id": "u-1", "role": "internal", "email": "ravi@example.com", "name": "Ravi"}
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.addCleanup(app.dependency_overrides.pop, get_current_user, None)
        self.flag_id = await _flag(self.fake)
        self.url = f"/api/customers/orders/{ORDER_ID}/payment-reconciliation/{self.flag_id}/resolve"

    async def _post(self, url, body):
        async with AsyncClient(base_url="http://test", transport=ASGITransport(app)) as c:
            return await c.post(url, json=body)

    async def test_staff_resolve_returns_updated_flags(self):
        r = await self._post(self.url, {"note": "  Refunded in Razorpay, rfnd_9  "})
        self.assertEqual(r.status_code, 200, r.text)
        (item,) = r.json()["paymentReconciliation"]
        self.assertEqual((item["resolvedBy"], item["resolutionNote"]), ("Ravi", "Refunded in Razorpay, rfnd_9"))

        r = await self._post(self.url, {"note": "again"})
        self.assertEqual(r.status_code, 409, r.text)

    async def test_note_is_required(self):
        self.assertEqual((await self._post(self.url, {})).status_code, 422)
        self.assertEqual((await self._post(self.url, {"note": "ok"})).status_code, 422)
        r = await self._post(self.url, {"note": "     "})
        self.assertEqual(r.status_code, 400, r.text)
        (item,) = await service.get_payment_reconciliation(ORDER_ID, client=self.fake)
        self.assertIsNone(item["resolvedAt"])

    async def test_unknown_or_malformed_flag_is_404(self):
        r = await self._post(f"/api/customers/orders/{ORDER_ID}/payment-reconciliation/not-a-uuid/resolve", {"note": "refunded"})
        self.assertEqual(r.status_code, 404, r.text)
        r = await self._post(f"/api/customers/orders/{ORDER_ID}/payment-reconciliation/{uuid.uuid4()}/resolve", {"note": "refunded"})
        self.assertEqual(r.status_code, 404, r.text)

    async def test_customer_cannot_resolve(self):
        self.user = {"id": "c-1", "role": "customer", "email": "c@example.com"}
        r = await self._post(self.url, {"note": "refunded"})
        self.assertEqual(r.status_code, 403, r.text)
        (item,) = await service.get_payment_reconciliation(ORDER_ID, client=self.fake)
        self.assertIsNone(item["resolvedAt"])


if __name__ == "__main__":
    unittest.main()
