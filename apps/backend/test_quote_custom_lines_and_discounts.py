"""Focused regression tests for issue #553:
Quote Builder customLineItems & quote-level discounts end-to-end.
Uses an in-memory fake DB + ASGITransport so it runs deterministically
without requiring a live PostgreSQL instance.
"""

import unittest
import uuid
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport
from pydantic import ValidationError

from app.api.routes.auth import create_access_token
from app.api.routes.quotes import router as quotes_router
from app.services.quote_totals import (
    CustomLineItemInput,
    compute_quote_group_snapshot,
    customer_safe_snapshot,
    extract_quote_group_snapshot,
)

test_app = FastAPI()
test_app.include_router(quotes_router, prefix="/api/quotes")



def _quote_sent_capture():
    """#466: the quote-ready email goes out as a quote.sent notification event,
    whose priceText is the line the email shows. Capture it instead of SMTP."""
    from app.services.notifications import STATUS_SENT
    publish = AsyncMock(return_value=SimpleNamespace(id="ev-1"))
    process = AsyncMock(return_value={"results": {"d-1": STATUS_SENT}})
    return publish, process


def _sent_price_text(publish):
    sent = [c.kwargs for c in publish.await_args_list if c.kwargs.get("event_type") == "quote.sent"]
    assert len(sent) == 1, publish.await_args_list
    return sent[0]["payload"]["priceText"]

class _FakeRow(SimpleNamespace):
    def __iter__(self):
        return iter(self.__dict__.items())


def _unwrap_json(val):
    """Extract raw dict from Prisma Json wrapper or return as-is."""
    if val is None:
        return None
    if hasattr(val, "data"):
        return val.data
    return val


class _FakeQuoteLineItemTable:
    def __init__(self, rows: list):
        self.rows = rows

    async def create(self, data: dict, include=None):
        row = _FakeRow(
            id=data.get("id") or str(uuid.uuid4()),
            quoteGroupId=data.get("quoteGroupId"),
            customerId=(data.get("customer") or {}).get("connect", {}).get("id"),
            orderId=(data.get("order") or {}).get("connect", {}).get("id"),
            projectId=(data.get("project") or {}).get("connect", {}).get("id"),
            materialId=(data.get("material") or {}).get("connect", {}).get("id"),
            processId=(data.get("process") or {}).get("connect", {}).get("id"),
            machineId=(data.get("machine") or {}).get("connect", {}).get("id"),
            quantity=data.get("quantity", 1),
            status=str(data.get("status", "draft")),
            calculatedPrice=float(data.get("calculatedPrice", 0.0)),
            taxAmount=float(data.get("taxAmount", 0.0)),
            shippingPrice=float(data.get("shippingPrice", 0.0)),
            filamentGrams=data.get("filamentGrams"),
            folderPath=data.get("folderPath"),
            internalNotes=data.get("internalNotes"),
            materialCost=data.get("materialCost"),
            machineTimeCost=data.get("machineTimeCost"),
            supportCost=data.get("supportCost"),
            laborCost=data.get("laborCost"),
            color=data.get("color"),
            configJson=_unwrap_json(data.get("configJson")),
            slicerJson=None,
            engineSnapshotJson=_unwrap_json(data.get("engineSnapshotJson")),
            dfmAnalysisJson=None,
            geometryHash=None,
            statusActorId=data.get("statusActorId"),
            statusUpdatedAt=data.get("statusUpdatedAt"),
            sentAt=data.get("sentAt"),
            sentById=data.get("sentById"),
            expiresAt=None,
            createdAt=data.get("createdAt") or datetime.utcnow(),
            customer=None,
            order=None,
            project=None,
            material=None,
            process=None,
            machine=None,
        )
        self.rows.append(row)
        return row

    async def find_many(self, where=None, order=None, include=None):
        where = where or {}
        out = []
        for r in self.rows:
            if "quoteGroupId" in where:
                val = where["quoteGroupId"]
                if isinstance(val, dict) and val == {"not": None}:
                    if r.quoteGroupId is None:
                        continue
                elif r.quoteGroupId != val:
                    continue
            if "orderId" in where and r.orderId != where["orderId"]:
                continue
            if "status" in where:
                st = where["status"]
                if isinstance(st, dict) and "not_in" in st:
                    if r.status in st["not_in"]:
                        continue
                elif isinstance(st, dict) and "in" in st:
                    if r.status not in [str(x) for x in st["in"]]:
                        continue
                elif r.status != st:
                    continue
            if "sentAt" in where:
                sa = where["sentAt"]
                if isinstance(sa, dict) and sa == {"not": None}:
                    if r.sentAt is None:
                        continue
            out.append(r)
        return out

    async def find_unique(self, where=None, include=None):
        where = where or {}
        for r in self.rows:
            if r.id == where.get("id"):
                return r
        return None

    async def update(self, where=None, data=None, include=None):
        row = await self.find_unique(where=where)
        if not row:
            return None
        for k, v in (data or {}).items():
            if k == "configJson":
                setattr(row, k, _unwrap_json(v))
            elif k == "status":
                setattr(row, k, str(v.value if hasattr(v, "value") else v))
            else:
                setattr(row, k, v)
        return row

    async def update_many(self, where=None, data=None):
        where = where or {}
        count = 0
        for r in self.rows:
            if "orderId" in where and r.orderId != where["orderId"]:
                continue
            if "id" in where and isinstance(where["id"], dict) and "not_in" in where["id"]:
                if r.id in where["id"]["not_in"]:
                    continue
            if "status" in where:
                st = where["status"]
                if isinstance(st, dict) and "in" in st:
                    if r.status not in [str(x.value if hasattr(x, "value") else x) for x in st["in"]]:
                        continue
                elif r.status != str(st):
                    continue
            if "sentAt" in where and where["sentAt"] is None and r.sentAt is not None:
                continue
            if "quoteGroupId" in where and where["quoteGroupId"] == {"not": None} and r.quoteGroupId is None:
                continue
            for k, v in (data or {}).items():
                setattr(r, k, str(v.value if hasattr(v, "value") else v) if k == "status" else v)
            count += 1
        return count


class _FakeOrderTable:
    def __init__(self, orders: dict):
        self.orders = orders

    async def find_unique(self, where=None, include=None):
        return self.orders.get((where or {}).get("id"))

    async def update(self, where=None, data=None):
        order = self.orders.get((where or {}).get("id"))
        if not order:
            return None
        for k, v in (data or {}).items():
            setattr(order, k, v)
        return order


class _FakeTxContext:
    def __init__(self, fake_db):
        self.fake_db = fake_db

    async def __aenter__(self):
        return self.fake_db

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeDb:
    def __init__(self, users: dict, orders: dict, customers: dict):
        self.quote_rows: list = []
        self.quotelineitem = _FakeQuoteLineItemTable(self.quote_rows)
        self.order = _FakeOrderTable(orders)
        self.users = users
        self.customers = customers
        self.activity_logs: list = []

        class _UserTable:
            def __init__(self, u):
                self._u = u
            async def find_unique(self, where=None):
                return self._u.get((where or {}).get("id"))

        class _CustomerTable:
            def __init__(self, c):
                self._c = c
            async def find_unique(self, where=None):
                return self._c.get((where or {}).get("id"))
            async def find_first(self, where=None):
                return None

        class _OrderItemTable:
            async def find_many(self, where=None, include=None):
                return []
            async def update(self, where=None, data=None):
                return None

        class _UploadedFileTable:
            async def find_many(self, where=None, order=None):
                return []

        class _ActivityLogTable:
            def __init__(self, logs):
                self._logs = logs
            async def create(self, data=None):
                self._logs.append(data)
                return data

        self.user = _UserTable(users)
        self.customer = _CustomerTable(customers)
        self.orderitem = _OrderItemTable()
        self.uploadedfile = _UploadedFileTable()
        self.activitylog = _ActivityLogTable(self.activity_logs)

    def tx(self, **kwargs):
        return _FakeTxContext(self)


class TestQuoteTotalsUnit(unittest.TestCase):
    def test_paise_rounding_no_drift(self):
        snap = compute_quote_group_snapshot(
            [{"calculatedPrice": 333.33, "quantity": 3}],
            custom_line_items=[
                {"description": "Rush", "category": "rush", "quantity": 2, "unitPrice": 125.55, "totalPrice": 251.10}
            ],
            discount_percent=17.5,
            discount_reason="VIP",
            applicable_shipping=40.0,
        )
        # 333.33 * 3 = 999.99; + 251.10 = 1251.09 gross
        self.assertEqual(snap["partsSubtotal"], 999.99)
        self.assertEqual(snap["customServicesSubtotal"], 251.10)
        self.assertEqual(snap["grossSubtotal"], 1251.09)
        # 125109 paise * 0.175 = 21894.075 -> 21894 paise = 218.94
        self.assertEqual(snap["discountAmount"], 218.94)
        self.assertEqual(snap["discountedSubtotal"], 1032.15)
        # 103215 paise * 0.18 = 18578.7 -> 18579 paise = 185.79
        self.assertEqual(snap["taxAmount"], 185.79)
        self.assertEqual(snap["shippingPrice"], 40.0)
        self.assertEqual(snap["totalAmount"], 1257.94)

    def test_delivery_remains_server_owned_and_untaxed_with_shipping_custom_line(self):
        snap = compute_quote_group_snapshot(
            [{"calculatedPrice": 500.0, "quantity": 1}],
            custom_line_items=[
                {"description": "Special Crating", "category": "shipping", "quantity": 1, "unitPrice": 40.0, "totalPrice": 40.0}
            ],
            discount_percent=0.0,
            applicable_shipping=40.0,
        )
        self.assertEqual(snap["customServicesSubtotal"], 40.0)
        self.assertEqual(snap["shippingPrice"], 40.0)
        self.assertEqual(snap["discountedSubtotal"], 540.0)
        self.assertEqual(snap["taxAmount"], 97.2)
        self.assertEqual(snap["totalAmount"], 677.2)

    def test_validation_rejects_bad_custom_line_inputs(self):
        with self.assertRaises(ValidationError):
            CustomLineItemInput(description="   ", category="other", quantity=1, unitPrice=10)
        with self.assertRaises(ValidationError):
            CustomLineItemInput(description="Fee", category="invalid_cat", quantity=1, unitPrice=10)
        with self.assertRaises(ValidationError):
            CustomLineItemInput(description="Fee", category="other", quantity=0, unitPrice=10)
        with self.assertRaises(ValidationError):
            CustomLineItemInput(description="Fee", category="other", quantity=1, unitPrice=-5)
        with self.assertRaises(ValidationError):
            CustomLineItemInput(description="Fee", category="other", quantity=2, unitPrice=10, totalPrice=99)


class TestQuoteCustomLinesAndDiscountsAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.staff_id = str(uuid.uuid4())
        self.cust_user_id = str(uuid.uuid4())
        self.customer_id = str(uuid.uuid4())
        self.order_id = str(uuid.uuid4())

        self.customer = SimpleNamespace(
            id=self.customer_id,
            name="Acme Buyer",
            email="buyer@acme.test",
            company="Acme",
        )
        self.order = SimpleNamespace(
            id=self.order_id,
            orderNumber="FW-TEST-553",
            status="placed",
            userId=self.cust_user_id,
            customerId=self.customer_id,
            customer=self.customer,
            deliveryMethod="courier",
            deliveryCost=40.0,
            deliveryCostPaise=4000,
            subtotal=1000.0,
            subtotalPaise=100000,
            taxAmount=180.0,
            taxAmountPaise=18000,
            totalAmount=1220.0,
            totalAmountPaise=122000,
            paidAt=None,
            items=[],
        )
        users = {
            self.staff_id: SimpleNamespace(
                id=self.staff_id, email="staff@fracktal.test", role="internal", name="Staff", phone=None, company=None, passwordHash="$2b$12$test-hash", createdAt=datetime.utcnow()
            ),
            self.cust_user_id: SimpleNamespace(
                id=self.cust_user_id, email="buyer@acme.test", role="customer", name="Acme Buyer", phone=None, company="Acme", createdAt=datetime.utcnow()
            ),
        }
        self.fake_db = _FakeDb(users, {self.order_id: self.order}, {self.customer_id: self.customer})
        self.staff_token = create_access_token(data={"sub": self.staff_id, "role": "internal"})
        self.cust_token = create_access_token(data={"sub": self.cust_user_id, "role": "customer", "email": "buyer@acme.test"})

    async def test_end_to_end_create_reload_send_and_accept_with_custom_lines_and_discount(self):
        publish, process = _quote_sent_capture()
        with patch("app.api.routes.quotes.db", self.fake_db), \
             patch("app.api.routes.auth.db", self.fake_db), \
             patch("app.services.notifications.publish_quote_event", publish), \
             patch("app.services.notifications.process_event", process), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("noreply@test", "Fracktal", "reply@test"))):
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                # 1. Invalid discount returns 422, not 500
                bad_res = await client.post(
                    "/api/quotes/",
                    headers={"Authorization": f"Bearer {self.staff_token}"},
                    json={
                        "items": [{"customerId": self.customer_id, "orderId": self.order_id, "calculatedPrice": 500, "quantity": 2}],
                        "customLineItems": [],
                        "discountPercent": 150,
                    },
                )
                self.assertEqual(bad_res.status_code, 422)

                # 2. Save quote group with custom line + Delivery + 10% discount
                create_res = await client.post(
                    "/api/quotes/",
                    headers={"Authorization": f"Bearer {self.staff_token}"},
                    json={
                        "items": [
                            {
                                "customerId": self.customer_id,
                                "orderId": self.order_id,
                                "calculatedPrice": 500.0,
                                "quantity": 2,
                                "filamentGrams": 50.0,
                                "configJson": {"priceSource": "manual", "fileName": "part.stl"},
                            }
                        ],
                        "customLineItems": [
                            {"description": "Vapor Smoothing", "category": "finishing", "quantity": 1, "unitPrice": 200.0, "totalPrice": 200.0},
                        ],
                        "discountPercent": 10.0,
                        "discountReason": "Loyalty",
                    },
                )
                self.assertEqual(create_res.status_code, 201, create_res.text)
                created_body = create_res.json()
                group_id = created_body["items"][0]["quoteGroupId"]
                # Parts = 1000, Custom = 200 -> Gross = 1200 -> Discount 10% = 120 -> Discounted = 1080 -> GST 18% = 194.40 -> Server Delivery = 40.0 -> Total = 1314.40
                self.assertEqual(created_body["quoteGroup"]["totalAmount"], 1314.4)

                # Attach relations for send/get lookups on fake rows
                for r in self.fake_db.quote_rows:
                    r.customer = self.customer
                    r.order = self.order

                # 3. Send quote group
                send_res = await client.post(
                    f"/api/quotes/groups/{group_id}/send",
                    headers={"Authorization": f"Bearer {self.staff_token}"},
                )
                self.assertEqual(send_res.status_code, 200, send_res.text)
                self.assertTrue(send_res.json()["emailSent"])
                self.assertIn("Rs.1314.40", _sent_price_text(publish))

                # 4. Customer GET /api/quotes/groups/{group_id} sees breakdown without leaking staff-only configJson
                get_res = await client.get(
                    f"/api/quotes/groups/{group_id}",
                    headers={"Authorization": f"Bearer {self.cust_token}"},
                )
                self.assertEqual(get_res.status_code, 200, get_res.text)
                grp = get_res.json()
                self.assertEqual(grp["partsSubtotal"], 1000.0)
                self.assertEqual(grp["customServicesSubtotal"], 200.0)
                self.assertEqual(grp["discountPercent"], 10.0)
                self.assertEqual(grp["discountReason"], "Loyalty")
                self.assertEqual(grp["discountAmount"], 120.0)
                self.assertEqual(grp["taxAmount"], 194.4)
                self.assertEqual(grp["shippingPrice"], 40.0)
                self.assertEqual(grp["totalAmount"], 1314.4)
                self.assertNotIn("configJson", grp["items"][0])

                # 5. Customer accepts quote -> order totals match accepted quote
                accept_res = await client.patch(
                    f"/api/quotes/groups/{group_id}/status",
                    headers={"Authorization": f"Bearer {self.cust_token}"},
                    json={"status": "accepted"},
                )
                self.assertEqual(accept_res.status_code, 200, accept_res.text)
                self.assertEqual(self.order.status, "quote_approved")
                self.assertEqual(self.order.subtotal, 1080.0)
                self.assertEqual(self.order.taxAmount, 194.4)
                self.assertEqual(self.order.deliveryCost, 40.0)
                self.assertEqual(self.order.totalAmount, 1314.4)
                self.assertEqual(self.order.totalAmountPaise, 131440)

    async def test_legacy_quote_group_without_snapshot_still_loads(self):
        legacy_group_id = str(uuid.uuid4())
        legacy_item = _FakeRow(
            id=str(uuid.uuid4()),
            quoteGroupId=legacy_group_id,
            customerId=self.customer_id,
            orderId=None,
            projectId=None,
            materialId=None,
            processId=None,
            machineId=None,
            quantity=2,
            status="sent",
            calculatedPrice=300.0,
            taxAmount=108.0,
            shippingPrice=40.0,
            filamentGrams=20.0,
            folderPath=None,
            internalNotes=None,
            materialCost=None,
            machineTimeCost=None,
            supportCost=None,
            laborCost=None,
            color=None,
            configJson={"fileName": "legacy.stl"},
            slicerJson=None,
            engineSnapshotJson=None,
            dfmAnalysisJson=None,
            geometryHash=None,
            statusActorId=None,
            statusUpdatedAt=None,
            sentAt=datetime.utcnow(),
            sentById=self.staff_id,
            expiresAt=None,
            createdAt=datetime.utcnow(),
            customer=self.customer,
            order=None,
            project=None,
            material=None,
            process=None,
            machine=None,
        )
        self.fake_db.quote_rows.append(legacy_item)

        with patch("app.api.routes.quotes.db", self.fake_db), \
             patch("app.api.routes.auth.db", self.fake_db):
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                res = await client.get(
                    f"/api/quotes/groups/{legacy_group_id}",
                    headers={"Authorization": f"Bearer {self.cust_token}"},
                )
                self.assertEqual(res.status_code, 200, res.text)
                data = res.json()
                self.assertEqual(data["subtotal"], 600.0)
                self.assertEqual(data["taxAmount"], 108.0)
                self.assertEqual(data["shippingPrice"], 40.0)
                self.assertEqual(data["totalAmount"], 748.0)
                self.assertEqual(data["customLineItems"], [])
                self.assertEqual(data["discountPercent"], 0.0)

    async def test_assembly_custom_line_category_saves_successfully(self):
        with patch("app.api.routes.quotes.db", self.fake_db), \
             patch("app.api.routes.auth.db", self.fake_db):
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                res = await client.post(
                    "/api/quotes/",
                    headers={"Authorization": f"Bearer {self.staff_token}"},
                    json={
                        "items": [{"customerId": self.customer_id, "orderId": self.order_id, "calculatedPrice": 500.0, "quantity": 1}],
                        "customLineItems": [
                            {"description": "Final Assembly", "category": "assembly", "quantity": 1, "unitPrice": 200.0, "totalPrice": 200.0}
                        ],
                        "discountPercent": 0,
                    },
                )
        self.assertEqual(res.status_code, 201, res.text)
        snap = res.json()["quoteGroup"]
        self.assertEqual(snap["customLineItems"][0]["category"], "assembly")
        self.assertEqual(snap["customServicesSubtotal"], 200.0)
        self.assertEqual(snap["totalAmount"], 866.0)

    async def test_single_line_send_email_matches_discounted_standalone_quote_total(self):
        publish, process = _quote_sent_capture()
        with patch("app.api.routes.quotes.db", self.fake_db), \
             patch("app.api.routes.auth.db", self.fake_db), \
             patch("app.services.notifications.publish_quote_event", publish), \
             patch("app.services.notifications.process_event", process), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("noreply@test", "Fracktal", "reply@test"))):
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                create_res = await client.post(
                    "/api/quotes/",
                    headers={"Authorization": f"Bearer {self.staff_token}"},
                    json={
                        "items": [{"customerId": self.customer_id, "calculatedPrice": 1000.0, "quantity": 1}],
                        "customLineItems": [],
                        "discountPercent": 10,
                        "discountReason": "Loyalty",
                    },
                )
                self.assertEqual(create_res.status_code, 201, create_res.text)
                line_id = create_res.json()["items"][0]["id"]
                group_id = create_res.json()["items"][0]["quoteGroupId"]
                self.fake_db.quotelineitem.rows[-1].customer = self.customer

                send_res = await client.post(
                    f"/api/quotes/{line_id}/send",
                    headers={"Authorization": f"Bearer {self.staff_token}"},
                )
                self.assertEqual(send_res.status_code, 200, send_res.text)

                group_res = await client.get(
                    f"/api/quotes/groups/{group_id}",
                    headers={"Authorization": f"Bearer {self.cust_token}"},
                )
                self.assertEqual(group_res.status_code, 200, group_res.text)
                self.assertEqual(group_res.json()["total"], 1102.0)
                self.assertEqual(group_res.json()["totalAmount"], 1102.0)
                self.assertTrue(group_res.json()["shippingIfDelivered"])
                self.assertEqual(group_res.json()["pickupTotal"], 1062.0)

        body = _sent_price_text(publish)
        self.assertIn("Rs.1102.00 delivered", body)
        self.assertIn("Rs.1062.00 if you collect it", body)
        self.assertIn("Rs.1062.00", body)
        self.assertNotIn("Rs.1180.00", body)

    async def test_rejected_builder_quote_resending_from_order_page_does_not_leak_snapshot(self):
        from app.api.routes.customer import approve_order_quote, send_order_quote

        old_snapshot = {
            "partsSubtotal": 1000.0,
            "customLineItems": [
                {"id": "c1", "description": "Rush", "category": "rush", "quantity": 1, "unitPrice": 200.0, "totalPrice": 200.0},
                {"id": "c2", "description": "Delivery", "category": "shipping", "quantity": 1, "unitPrice": 150.0, "totalPrice": 150.0},
            ],
            "customServicesSubtotal": 350.0,
            "grossSubtotal": 1350.0,
            "discountPercent": 10.0,
            "discountReason": "Promo",
            "discountAmount": 135.0,
            "discountedSubtotal": 1215.0,
            "taxAmount": 218.7,
            "shippingPrice": 0.0,
            "totalAmount": 1433.7,
        }
        rejected_ql = SimpleNamespace(
            id="ql-rej",
            status="rejected",
            configJson={"fileName": "part.stl", "quoteGroupSnapshot": old_snapshot},
        )
        order_item = SimpleNamespace(
            id="oi-1",
            orderId="ord-leak",
            quantity=1,
            unitPrice=1000.0,
            totalPrice=1000.0,
            folderPath="orders/ord-leak/part.stl",
            color=None,
            fileName="part.stl",
            quoteLineId="ql-rej",
            reviewReason=None,
            quoteLine=rejected_ql,
        )
        order_obj = SimpleNamespace(
            id="ord-leak",
            orderNumber="FW-LEAK",
            status="placed",
            userId=self.cust_user_id,
            customerId=self.customer_id,
            customer=self.customer,
            contactEmail="buyer@acme.test",
            billingName="Acme Buyer",
            reviewBeforePayment=True,
            deliveryMethod="courier",
            deliveryCost=40.0,
            subtotal=1000.0,
            taxAmount=180.0,
            totalAmount=1220.0,
            paidAt=None,
            items=[order_item],
            quoteLineItems=[rejected_ql],
        )

        created_quotes = []

        async def _create_ql(data=None):
            d = dict(data or {})
            cfg = d.get("configJson")
            if hasattr(cfg, "data"):
                cfg = cfg.data
            ql = SimpleNamespace(
                id=f"ql-new-{len(created_quotes) + 1}",
                orderId=d.get("orderId"),
                quoteGroupId=d.get("quoteGroupId"),
                status=str(getattr(d.get("status"), "value", d.get("status"))),
                calculatedPrice=d.get("calculatedPrice"),
                taxAmount=d.get("taxAmount"),
                shippingPrice=d.get("shippingPrice"),
                quantity=d.get("quantity", 1),
                configJson=cfg,
                sentAt=d.get("sentAt"),
            )
            created_quotes.append(ql)
            order_obj.quoteLineItems = [ql]
            order_item.quoteLine = ql
            order_item.quoteLineId = ql.id
            return ql

        async def _update_order(where=None, data=None):
            for k, v in (data or {}).items():
                if k == "status":
                    order_obj.status = str(getattr(v, "value", v))
                elif hasattr(order_obj, k):
                    setattr(order_obj, k, v)
            return order_obj

        async def _update_order_many(where=None, data=None):
            await _update_order(where=where, data=data)
            return 1

        tx = MagicMock()
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(return_value=order_obj)
        tx.order.update = AsyncMock(side_effect=_update_order)
        tx.order.update_many = AsyncMock(side_effect=_update_order_many)
        tx.quotelineitem.create = AsyncMock(side_effect=_create_ql)
        tx.quotelineitem.find_unique = AsyncMock(return_value=rejected_ql)
        tx.quotelineitem.update_many = AsyncMock(side_effect=lambda where=None, data=None: len(order_obj.quoteLineItems))
        tx.quotelineitem.find_many = AsyncMock(side_effect=lambda where=None: order_obj.quoteLineItems)
        tx.orderitem.update = AsyncMock()
        tx.activitylog.create = AsyncMock()

        class _TxCtx:
            async def __aenter__(self_inner):
                return tx
            async def __aexit__(self_inner, *a):
                return False

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order_obj)
        db_mock.order.update = AsyncMock(side_effect=_update_order)
        db_mock.payment.find_many = AsyncMock(return_value=[])
        db_mock.quotelineitem.find_many = AsyncMock(side_effect=lambda where=None: order_obj.quoteLineItems)
        db_mock.tx = MagicMock(return_value=_TxCtx())

        staff_user = {"id": self.staff_id, "email": "staff@fracktal.test", "role": "internal"}
        cust_user = {"id": self.cust_user_id, "email": "buyer@acme.test", "role": "customer"}

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.quotes.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.services.email.send_email_async", AsyncMock(return_value=True)):
            await send_order_quote("ord-leak", current_user=staff_user)
            sent_ql = created_quotes[-1]
            self.assertNotIn("quoteGroupSnapshot", sent_ql.configJson)

            await approve_order_quote("ord-leak", current_user=cust_user)

        self.assertEqual(order_obj.status, "quote_approved")
        self.assertEqual(order_obj.subtotal, 1000.0)
        self.assertEqual(order_obj.taxAmount, 180.0)
        self.assertEqual(order_obj.deliveryCost, 40.0)
        self.assertEqual(order_obj.totalAmount, 1220.0)

    def test_order_adjustments_and_invoice_pdf_render_discount_and_services(self):
        from app.services.quote_totals import build_order_adjustments_from_snapshot
        from app.services.invoice import generate_invoice_pdf

        snap = compute_quote_group_snapshot(
            [{"calculatedPrice": 1000.0, "quantity": 1}],
            custom_line_items=[
                {"description": "Assembly", "category": "assembly", "quantity": 1, "unitPrice": 200.0, "totalPrice": 200.0}
            ],
            discount_percent=10.0,
            discount_reason="Partner",
            applicable_shipping=40.0,
        )
        adjs = build_order_adjustments_from_snapshot(snap)
        self.assertEqual(len(adjs), 2)
        self.assertEqual(adjs[0]["type"], "service")
        self.assertEqual(adjs[0]["amount"], 200.0)
        self.assertEqual(adjs[1]["type"], "discount")
        self.assertEqual(adjs[1]["amount"], -120.0)
        self.assertEqual(adjs[1]["amountPaise"], -12000)
        self.assertTrue(adjs[1]["taxable"])

        order_obj = SimpleNamespace(
            id="ord-inv-1",
            orderNumber="FW-INV-1",
            createdAt=datetime.utcnow(),
            billingName="Acme Buyer",
            contactEmail="buyer@acme.test",
            contactPhone=None,
            deliveryLine1=None,
            deliveryCity=None,
            deliveryState=None,
            deliveryPincode=None,
            deliveryCountry=None,
            customer=self.customer,
            items=[
                SimpleNamespace(
                    fileName="bracket.stl",
                    materialName="PLA",
                    processName="FDM",
                    quantity=1,
                    unitPrice=1000.0,
                    unitPricePaise=100000,
                    totalPrice=1000.0,
                    totalPricePaise=100000,
                )
            ],
            adjustments=[SimpleNamespace(**a) for a in adjs],
            subtotal=snap["discountedSubtotal"],
            subtotalPaise=snap["discountedSubtotalPaise"],
            taxAmount=snap["taxAmount"],
            taxAmountPaise=snap["taxAmountPaise"],
            deliveryCost=snap["shippingPrice"],
            deliveryCostPaise=snap["shippingPricePaise"],
            totalAmount=snap["totalAmount"],
            totalAmountPaise=snap["totalAmountPaise"],
        )
        pdf_bytes = generate_invoice_pdf(order_obj)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))



class TestOrderAdjustmentsMatchTheOrderTotals(unittest.IsolatedAsyncioTestCase):
    """The adjustment rows must explain the totals written to the order:
    Parts + services - discount = Subtotal on the invoice. The stored
    quoteGroupSnapshot can be stale (a staff PATCH changed a line's price after
    it was sent), and the order is priced from the re-validated snapshot, so
    the rows have to come from that one too."""

    async def test_sync_writes_the_discount_row_from_the_revalidated_snapshot(self):
        from main import app
        from app.api.routes import quotes as quotes_mod

        # Saved when the part cost 1000: a 10% discount of 100.
        stale = compute_quote_group_snapshot([{"calculatedPrice": 1000.0, "quantity": 1}], discount_percent=10.0)
        self.assertEqual(stale["discountAmount"], 100.0)
        # The line now costs 2000, so the order's discount is 200.
        line = SimpleNamespace(
            id="ql-1", orderId="ord-1", calculatedPrice=2000.0, quantity=1, folderPath="a.stl",
            sentAt=datetime.utcnow(), quoteGroupId="g-1", status="sent",
            configJson={"quoteGroupSnapshot": stale},
        )
        order = SimpleNamespace(id="ord-1", orderNumber="FW-1", status="placed", items=[])
        client = MagicMock()
        client.order.find_unique = AsyncMock(return_value=order)
        client.order.update = AsyncMock()
        client.quotelineitem.find_many = AsyncMock(return_value=[line])
        client.orderadjustment.delete_many = AsyncMock()
        client.orderadjustment.create = AsyncMock()

        with patch.object(quotes_mod, "calculate_order_delivery_cost", return_value=0.0):
            await quotes_mod._sync_order_pricing_from_quotes("ord-1", client=client)

        order_data = client.order.update.await_args.kwargs["data"]
        self.assertEqual(order_data["subtotal"], 1800.0)
        rows = [c.kwargs["data"] for c in client.orderadjustment.create.await_args_list]
        discounts = [r for r in rows if r["type"] == "discount"]
        self.assertEqual(len(discounts), 1)
        self.assertEqual(discounts[0]["amount"], -200.0)
        self.assertEqual(discounts[0]["amountPaise"], -20000)
        # Parts + adjustments reconcile with the subtotal written to the order.
        self.assertEqual(2000.0 + sum(r["amount"] for r in rows), order_data["subtotal"])


    async def test_order_created_from_a_quote_writes_adjustments_from_the_revalidated_snapshot(self):
        from app.services import orders as orders_mod

        stale = compute_quote_group_snapshot([{"calculatedPrice": 1000.0, "quantity": 1}], discount_percent=10.0)
        # Same MagicMock quote shape test_orders_service.py uses.
        quote = MagicMock(
            id="ql-1", expiresAt=None, dfmScore=None, quantity=1,
            calculatedPrice=2000.0, calculatedPricePaise=200000, geometryHash=None,
            configJson={"quoteGroupSnapshot": stale}, color=None, material=None, process=None,
        )
        created_order = SimpleNamespace(id="ord-new", orderNumber="FW-NEW")
        mock_db = MagicMock()
        mock_db.quotelineitem.find_unique = AsyncMock(return_value=quote)
        mock_db.quotelineitem.update = AsyncMock()
        mock_db.orderitem.find_first = AsyncMock(return_value=None)
        mock_db.order.find_first = AsyncMock(return_value=None)
        mock_db.order.create = AsyncMock(return_value=created_order)
        mock_db.order.update = AsyncMock(return_value=created_order)
        mock_db.orderadjustment.create = AsyncMock()

        with patch.object(orders_mod, "db", mock_db), \
                patch.object(orders_mod, "resolve_file_names", AsyncMock(return_value={})), \
                patch.object(orders_mod, "_promote_quote_files", AsyncMock()):
            result = await orders_mod.create_order_from_quote_lines(
                ["ql-1"], quote_group_snapshot=stale, delivery_cost=0.0,
            )

        self.assertEqual(result["subtotal"], 1800.0)
        rows = [c.kwargs["data"] for c in mock_db.orderadjustment.create.await_args_list]
        discounts = [r for r in rows if r["type"] == "discount"]
        self.assertEqual([d["amount"] for d in discounts], [-200.0])
        self.assertEqual(2000.0 + sum(r["amount"] for r in rows), result["subtotal"])

    async def test_standalone_quote_with_snapshot_preserves_courier_and_pickup_totals(self):
        """#559 + #566: standalone quote with custom lines + discount exposes both
        courier and pickup totals in email, GET, and accept-to-order."""
        from main import app
        from app.api.routes import quotes as quotes_mod

        cust_id = str(uuid.uuid4())
        cust_user_id = str(uuid.uuid4())
        staff_id = str(uuid.uuid4())
        customer = SimpleNamespace(id=cust_id, name="Asha", email="asha@acme.test", company="Acme")
        users = {
            staff_id: SimpleNamespace(
                id=staff_id, email="staff@fracktal.test", role="internal", name="Staff",
                phone=None, company=None, passwordHash="$2b$12$test-hash", createdAt=datetime.utcnow(),
            ),
            cust_user_id: SimpleNamespace(
                id=cust_user_id, email="asha@acme.test", role="customer", name="Asha",
                phone=None, company="Acme", createdAt=datetime.utcnow(),
            ),
        }
        fake_db = _FakeDb(users, {}, {cust_id: customer})
        staff_token = create_access_token(data={"sub": staff_id, "role": "internal"})
        cust_token = create_access_token(data={"sub": cust_user_id, "role": "customer", "email": "asha@acme.test"})

        with patch.object(quotes_mod, "db", fake_db), \
             patch("app.api.routes.auth.db", fake_db), \
             patch("app.services.notifications.publish_quote_event", AsyncMock(return_value=SimpleNamespace(id="ev-1"))) as publish, \
             patch("app.services.notifications.process_event", AsyncMock(return_value={"results": {}})), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("s@f.test", "Fracktal", None))):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                create_res = await client.post(
                    "/api/quotes/",
                    headers={"Authorization": f"Bearer {staff_token}"},
                    json={
                        "items": [
                            {
                                "customerId": cust_id,
                                "calculatedPrice": 500.0,
                                "quantity": 2,
                                "filamentGrams": 50.0,
                                "configJson": {"priceSource": "manual", "fileName": "part.stl"},
                            }
                        ],
                        "customLineItems": [
                            {"description": "Vapor Smoothing", "category": "finishing", "quantity": 1, "unitPrice": 200.0, "totalPrice": 200.0},
                        ],
                        "discountPercent": 10.0,
                    },
                )
                self.assertEqual(create_res.status_code, 201, create_res.text)
                group_id = create_res.json()["items"][0]["quoteGroupId"]
                for r in fake_db.quote_rows:
                    r.customer = customer

                send_res = await client.post(
                    f"/api/quotes/groups/{group_id}/send",
                    headers={"Authorization": f"Bearer {staff_token}"},
                )
                self.assertEqual(send_res.status_code, 200, send_res.text)
                body = _sent_price_text(publish)
                self.assertIn("Rs.1314.40 delivered, including Rs.40.00 shipping, or Rs.1274.40 if you collect it from us", body)

                get_res = await client.get(
                    f"/api/quotes/groups/{group_id}",
                    headers={"Authorization": f"Bearer {cust_token}"},
                )
                self.assertEqual(get_res.status_code, 200, get_res.text)
                grp = get_res.json()
                self.assertTrue(grp["shippingIfDelivered"])
                self.assertEqual(grp["shippingPrice"], 40.0)
                self.assertEqual(grp["pickupTotal"], 1274.4)
                self.assertEqual(grp["totalAmount"], 1314.4)

                with patch("app.services.orders.create_order_from_quote_lines", AsyncMock(return_value={"orderId": "o-1"})) as create_order_mock:
                    accept_courier = await client.patch(
                        f"/api/quotes/groups/{group_id}/status",
                        headers={"Authorization": f"Bearer {cust_token}"},
                        json={
                            "status": "accepted",
                            "delivery": {
                                "method": "courier",
                                "address": {
                                    "line1": "12 MG Road",
                                    "city": "Bengaluru",
                                    "state": "KA",
                                    "postalCode": "560001",
                                },
                            },
                        },
                    )
                    self.assertEqual(accept_courier.status_code, 200, accept_courier.text)
                    self.assertEqual(create_order_mock.await_args.kwargs["delivery_cost"], 40.0)
                    self.assertEqual(create_order_mock.await_args.kwargs["delivery_method"], "standard")
                    self.assertIsNotNone(create_order_mock.await_args.kwargs["quote_group_snapshot"])

                    accept_pickup = await client.patch(
                        f"/api/quotes/groups/{group_id}/status",
                        headers={"Authorization": f"Bearer {cust_token}"},
                        json={"status": "accepted", "delivery": {"method": "pickup"}},
                    )
                    self.assertEqual(accept_pickup.status_code, 200, accept_pickup.text)
                    self.assertEqual(create_order_mock.await_args.kwargs["delivery_cost"], 0.0)
                    self.assertEqual(create_order_mock.await_args.kwargs["delivery_method"], "pickup")


if __name__ == "__main__":
    unittest.main()
