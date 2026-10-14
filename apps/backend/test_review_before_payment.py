"""Review before payment (decided 2026-10-14).

Every order goes to our engineers before the customer pays: Continue submits
ready AND flagged parts as one order, staff quote it, the customer accepts
and pays, and only a paid order goes to production. Instant payment at
checkout is an admin setting, off by default. Mocked DB, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.services import orders as orders_mod  # noqa: E402
from app.services import checkout_mode  # noqa: E402

QID = "11111111-1111-1111-1111-111111111111"


def flagged_quote(**kw):
    base = dict(
        id=QID, expiresAt=None, internalNotes=None, dfmVerdict="block", dfmScore=12,
        engineSnapshotJson=None, quantity=2, calculatedPrice=150.0, calculatedPricePaise=15000,
        material=SimpleNamespace(name="PLA"), process=None, color="Black", folderPath="https://h/api/files/quote/a.stl",
        configJson={"infillPercent": 20}, geometryHash="ab", uploadedFileId=None, orderId=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def mock_db(quote):
    db = MagicMock()
    db.quotelineitem.find_unique = AsyncMock(return_value=quote)
    db.quotelineitem.update = AsyncMock()
    db.orderitem.find_first = AsyncMock(return_value=None)
    db.order.find_first = AsyncMock(return_value=None)
    db.project.find_unique = AsyncMock(return_value=None)
    db.order.create = AsyncMock(side_effect=lambda data, **k: SimpleNamespace(id="o1", **{
        k2: v for k2, v in data.items() if k2 not in ("items",)}))
    db.order.update = AsyncMock(side_effect=lambda where, data, **k: SimpleNamespace(
        id="o1", orderNumber="FW-1", items=data["items"]["create"], user=None))
    return db


class ReviewOrderCreation(unittest.IsolatedAsyncioTestCase):
    async def _create(self, quote, **kw):
        db = mock_db(quote)
        with patch.object(orders_mod, "db", db), \
             patch("app.services.config.get_config", AsyncMock(return_value={"settings": {"DFM_MIN_SCORE": 30}})), \
             patch.object(orders_mod, "resolve_file_names", AsyncMock(return_value={QID: "gear.stl"})), \
             patch.object(orders_mod, "_promote_quote_files", AsyncMock()):
            result = await orders_mod.create_order_from_quote_lines([QID] if quote else [], **kw)
        return db, result

    async def test_a_flagged_part_is_refused_for_direct_payment(self):
        with self.assertRaises(HTTPException) as e:
            await self._create(flagged_quote())
        self.assertEqual(e.exception.status_code, 400)

    async def test_for_review_a_flagged_part_joins_the_order_with_its_reason(self):
        db, result = await self._create(flagged_quote(), for_review=True)
        item = result["order"].items[0]
        self.assertIn("DFM block", item["reviewReason"])
        self.assertTrue(db.order.create.await_args.kwargs["data"]["reviewBeforePayment"])

    async def test_parts_without_a_price_join_the_same_order(self):
        unpriced = {"fileUrl": "https://h/api/files/quote/croc.stl", "fileName": "croc.stl", "quantity": 1,
                    "materialName": "PLA", "color": "Red", "infillPercent": 20,
                    "reason": "Mesh too complex to price automatically"}
        db, result = await self._create(flagged_quote(), for_review=True, review_items=[unpriced])
        items = result["order"].items
        self.assertEqual(len(items), 2)
        croc = items[1]
        self.assertEqual((croc["fileName"], croc["unitPrice"], croc["totalPrice"]), ("croc.stl", 0.0, 0.0))
        self.assertEqual(croc["reviewReason"], "Mesh too complex to price automatically")

    async def test_a_submission_of_only_unpriced_parts_is_allowed_for_review(self):
        unpriced = {"fileUrl": "https://h/api/files/quote/croc.stl", "fileName": "croc.stl", "quantity": 1}
        db, result = await self._create(None, for_review=True, review_items=[unpriced])
        self.assertEqual(result["order"].items[0]["reviewReason"], "Needs a quote from our engineers")


class Setting(unittest.IsolatedAsyncioTestCase):
    async def test_review_before_payment_is_the_default(self):
        with patch.object(checkout_mode, "get_app_setting", AsyncMock(return_value="false")):
            self.assertTrue(await checkout_mode.review_before_payment())
        with patch.object(checkout_mode, "get_app_setting", AsyncMock(return_value="true")):
            self.assertFalse(await checkout_mode.review_before_payment())

    async def test_the_customer_page_can_read_the_mode(self):
        from main import app
        with patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=True)):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.get("/api/customers/checkout-mode")
        self.assertEqual(r.json(), {"reviewBeforePayment": True})


class Production(unittest.IsolatedAsyncioTestCase):
    async def test_a_review_order_goes_to_production_only_after_payment(self):
        from main import app
        from app.api.routes.auth import get_current_user
        app.dependency_overrides[get_current_user] = lambda: {"id": "s1", "role": "internal"}
        self.addCleanup(app.dependency_overrides.pop, get_current_user, None)
        order = SimpleNamespace(id="o1", orderNumber="FW-1", status="placed", paymentMethod="pay_later",
                                reviewBeforePayment=True, items=[SimpleNamespace()], customer=None)
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order)
        with patch("app.api.routes.customer.db", db):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.post("/api/customers/orders/o1/send-to-production")
        self.assertEqual(r.status_code, 400)
        self.assertIn("submitted for review", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
