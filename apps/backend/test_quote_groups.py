"""#298: a multi-file order is quoted, sent, accepted and paid as ONE quote.

Pins the fixes from review: the group page's subtotal counts quantity (it
must never show less than the order charges), every line is owner-checked,
a quote from before groups still opens and accepts, a group send stamps
sentAt (#297's My Quotes filter), and one POST makes one group whose tax
sums to the group's rounded GST. Mocked DB, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import get_current_user  # noqa: E402
from app.services.money import DEFAULT_GST_RATE  # noqa: E402
from main import app  # noqa: E402

GID = "99999999-9999-9999-9999-999999999999"
CUSTOMER = {"id": "33333333-3333-3333-3333-333333333333", "email": "owner@example.com", "role": "customer"}
STAFF = {"id": "55555555-5555-5555-5555-555555555555", "email": "staff@example.com", "role": "internal"}


def line(i, **kw):
    base = dict(id=f"0000000{i}-0000-0000-0000-000000000000", quoteGroupId=GID, status="sent",
                orderId=None, projectId=None, customerId=None, sentAt=None,
                calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0)
    base.update(kw)
    return SimpleNamespace(**base)


class _Base(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)

    def as_(self, user):
        app.dependency_overrides[get_current_user] = lambda: user

    async def call(self, method, url, **kw):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            return await c.request(method, url, **kw)


class GroupReadTests(_Base):
    async def test_subtotal_counts_quantity_like_the_order_does(self):
        self.as_(CUSTOMER)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[line(1), line(2)])
        per_line = {
            line(1).id: {"id": line(1).id, "status": "sent", "calculatedPrice": 500.0, "quantity": 3, "taxAmount": 270.0, "shippingPrice": 40.0},
            line(2).id: {"id": line(2).id, "status": "sent", "calculatedPrice": 100.0, "quantity": 1, "taxAmount": 18.0, "shippingPrice": 40.0},
        }
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes.get_quote_line_item", AsyncMock(side_effect=lambda i, u: per_line[i])) as single:
            r = await self.call("GET", f"/api/quotes/groups/{GID}")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["subtotal"], 1600.0, "500 x 3 + 100 x 1")
        self.assertEqual(body["taxAmount"], 288.0)
        self.assertEqual(body["shippingPrice"], 40.0, "shipping once per quote, not per file")
        # Every line goes through the single-line GET: owner check, drafts
        # hidden from customers, and its enrichment -- for each line.
        self.assertEqual({c.args[0] for c in single.await_args_list}, set(per_line))

    async def test_a_line_the_customer_may_not_see_fails_the_whole_group(self):
        self.as_(CUSTOMER)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[line(1), line(2)])

        async def single(i, u):
            if i == line(2).id:
                raise HTTPException(status_code=404, detail="Item not found")  # e.g. still a draft
            return {"id": i, "status": "sent", "calculatedPrice": 1.0, "quantity": 1}

        with patch("app.api.routes.quotes.db", db), patch("app.api.routes.quotes.get_quote_line_item", AsyncMock(side_effect=single)):
            r = await self.call("GET", f"/api/quotes/groups/{GID}")
        self.assertEqual(r.status_code, 404)

    async def test_a_quote_from_before_groups_opens_by_its_own_id(self):
        self.as_(CUSTOMER)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes.get_quote_line_item", AsyncMock(return_value={"id": GID, "status": "sent", "calculatedPrice": 10.0, "quantity": 2})) as single:
            r = await self.call("GET", f"/api/quotes/groups/{GID}")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(single.await_args.args[0], GID)
        self.assertEqual(r.json()["subtotal"], 20.0)


class GroupStatusTests(_Base):
    async def test_every_line_is_owner_checked_before_anything_changes(self):
        self.as_(CUSTOMER)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[line(1), line(2)])
        owner = AsyncMock(side_effect=[None, HTTPException(status_code=403, detail="no")])
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._assert_quote_owner", owner), \
             patch("app.services.orders.create_order_from_quote_lines", AsyncMock()) as create_order:
            r = await self.call("PATCH", f"/api/quotes/groups/{GID}/status", json={"status": "accepted"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(owner.await_count, 2)
        create_order.assert_not_awaited()

    async def test_a_quote_from_before_groups_can_still_be_accepted(self):
        self.as_(CUSTOMER)
        legacy = line(1, id=GID, quoteGroupId=None)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(side_effect=[[], [legacy]])
        db.quotelineitem.find_unique = AsyncMock(return_value=legacy)
        db.tx = MagicMock()
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._assert_quote_owner", AsyncMock()), \
             patch("app.services.orders.create_order_from_quote_lines", AsyncMock()) as create_order:
            await self.call("PATCH", f"/api/quotes/groups/{GID}/status",
                            json={"status": "accepted", "delivery": {"method": "pickup"}})
        create_order.assert_awaited_once()
        self.assertEqual(create_order.await_args.args[0], [GID])


class GroupSendTests(_Base):
    # Paid means orders.paidAt (#503): orders here are unpaid unless a test
    # sets paidAt.

    async def _send(self, items):
        self.as_(STAFF)
        writes = []

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def update(where, data, include=None):
                    writes.append(data)
                    src = next(i for i in items if i.id == where["id"])
                    return SimpleNamespace(**{**vars(src), **data, "customer": None, "order": None, "project": None})

                tx.quotelineitem.update = update
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=items)
        db.tx = MagicMock(return_value=Tx())
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            r = await self.call("POST", f"/api/quotes/groups/{GID}/send")
        return r, writes

    async def test_group_send_stamps_sent_at_for_my_quotes(self):
        r, writes = await self._send([line(1, status="draft"), line(2, status="draft")])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(all(w.get("sentAt") and w.get("sentById") == STAFF["id"] for w in writes))

    async def test_resending_keeps_the_first_send_time(self):
        first = SimpleNamespace()  # any non-null sentAt
        _, writes = await self._send([line(1, status="sent", sentAt=first)])
        self.assertNotIn("sentAt", writes[0])

    async def test_unlinked_group_send_does_not_sync_any_order(self):
        with patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync:
            r, _ = await self._send([line(1, status="draft", orderId=None), line(2, status="draft", orderId=None)])
        self.assertEqual(r.status_code, 200, r.text)
        sync.assert_not_awaited()
        self.assertNotIn("reviewStage", r.json())

    async def test_multi_order_group_send_rejected_before_mutation(self):
        self.as_(STAFF)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[
            line(1, status="draft", orderId="ord-1"),
            line(2, status="draft", orderId="ord-2"),
        ])
        db.tx = MagicMock()
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync:
            r = await self.call("POST", f"/api/quotes/groups/{GID}/send")
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("multiple orders", r.json()["detail"].lower())
        db.tx.assert_not_called()
        sync.assert_not_awaited()

    async def _send_for_order(self, order_obj):
        self.as_(STAFF)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[line(1, status="draft", orderId="ord-1")])
        db.order.find_unique = AsyncMock(return_value=order_obj)
        db.tx = MagicMock()
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync:
            r = await self.call("POST", f"/api/quotes/groups/{GID}/send")
        return r, db, sync

    async def test_group_send_refused_once_the_order_moved_on(self):
        # Sending re-prices the order and supersedes its sent lines: never on
        # an order the customer approved, paid, or that is in production.
        for st in ("quote_approved", "pending_payment", "paid", "in_production", "cancelled"):
            r, db, sync = await self._send_for_order(SimpleNamespace(id="ord-1", status=st))
            self.assertEqual(r.status_code, 409, st)
            db.tx.assert_not_called()
            sync.assert_not_awaited()

    async def test_group_send_refused_when_a_placed_order_already_has_a_payment(self):
        from datetime import datetime, timezone
        r, db, sync = await self._send_for_order(
            SimpleNamespace(id="ord-1", status="placed", paidAt=datetime(2026, 12, 4, tzinfo=timezone.utc))
        )
        self.assertEqual(r.status_code, 409, r.text)
        db.tx.assert_not_called()
        sync.assert_not_awaited()

    async def test_linked_group_send_syncs_order_and_sets_quote_sent_stage(self):
        self.as_(STAFF)
        items = [
            line(1, status="draft", orderId="ord-1", folderPath="uploads/a.stl", calculatedPrice=500.0, quantity=2),
            line(2, status="draft", orderId="ord-1", folderPath="uploads/b.stl", calculatedPrice=150.0, quantity=1),
        ]
        order_obj = SimpleNamespace(
            id="ord-1",
            status="placed",
            reviewBeforePayment=True,
            deliveryCost=40.0,
            items=[
                SimpleNamespace(id="oi-1", folderPath="uploads/a.stl", quoteLineId="old-1"),
                SimpleNamespace(id="oi-2", folderPath="uploads/b.stl", quoteLineId="old-2"),
            ],
            customer=None,
        )
        superseded_calls = []
        activity_logs = []
        updated_lines = []

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def update(where, data, include=None):
                    src = next(i for i in items if i.id == where["id"])
                    upd = SimpleNamespace(**{**vars(src), **data, "customer": None, "order": order_obj, "project": None})
                    updated_lines.append(upd)
                    return upd

                async def update_many(where, data):
                    superseded_calls.append((where, data))
                    return 1

                async def create_log(data):
                    activity_logs.append(data)
                    return SimpleNamespace(id="log-1")

                tx.quotelineitem.update = update
                tx.quotelineitem.update_many = update_many
                tx.activitylog.create = create_log
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(side_effect=[
            items,          # send_quote_group lookup
            updated_lines,  # _sync_order_pricing_from_quotes lookup
        ])
        db.tx = MagicMock(return_value=Tx())
        db.order.find_unique = AsyncMock(return_value=order_obj)
        db.order.update = AsyncMock()
        db.orderitem.update = AsyncMock()

        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            r = await self.call("POST", f"/api/quotes/groups/{GID}/send")

        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["reviewStage"], "quote_sent")

        # Superseded prior sent/viewed quotes for the same order, excluding this group's lines.
        self.assertEqual(len(superseded_calls), 1)
        sup_where, sup_data = superseded_calls[0]
        self.assertEqual(sup_where["orderId"], "ord-1")
        self.assertEqual(sup_where["id"], {"not_in": [items[0].id, items[1].id]})
        self.assertEqual(str(sup_data["status"]), "cancelled")

        # Activity log matches send-quote semantics.
        self.assertEqual(len(activity_logs), 1)
        self.assertEqual(activity_logs[0]["action"], "quote_sent")

        # Order totals refreshed (500*2 + 150*1 = 1150; 18% GST = 207; delivery = 40 -> 1397), status untouched.
        order_patch = db.order.update.await_args.kwargs["data"]
        self.assertEqual(order_patch["subtotal"], 1150.0)
        self.assertEqual(order_patch["taxAmount"], 207.0)
        self.assertEqual(order_patch["totalAmount"], 1397.0)
        self.assertNotIn("status", order_patch)
        self.assertEqual(db.orderitem.update.await_count, 2)

        # review_stage service resolves the linked order to quote_sent.
        from app.services.review_stage import review_stage
        self.assertEqual(review_stage(order_obj, updated_lines), "quote_sent")

    async def test_linked_group_send_ignores_sync_failure(self):
        self.as_(STAFF)
        items = [line(1, status="draft", orderId="ord-1", calculatedPrice=250.0)]
        order_obj = SimpleNamespace(id="ord-1", status="placed", reviewBeforePayment=True, customer=None)

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def update(where, data, include=None):
                    src = next(i for i in items if i.id == where["id"])
                    return SimpleNamespace(**{**vars(src), **data, "customer": None, "order": order_obj, "project": None})

                tx.quotelineitem.update = update
                tx.quotelineitem.update_many = AsyncMock(return_value=0)
                tx.activitylog.create = AsyncMock()
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=items)
        db.tx = MagicMock(return_value=Tx())
        db.order.find_unique = AsyncMock(return_value=order_obj)

        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock(side_effect=RuntimeError("db hiccup"))), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            r = await self.call("POST", f"/api/quotes/groups/{GID}/send")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["reviewStage"], "quote_sent")

    async def test_resending_linked_group_keeps_sent_at_and_resyncs_order(self):
        self.as_(STAFF)
        first = SimpleNamespace()
        items = [line(1, status="sent", sentAt=first, orderId="ord-1", calculatedPrice=300.0)]
        order_obj = SimpleNamespace(id="ord-1", status="placed", reviewBeforePayment=True, customer=None)
        writes = []
        superseded_calls = []

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def update(where, data, include=None):
                    writes.append(data)
                    src = next(i for i in items if i.id == where["id"])
                    return SimpleNamespace(**{**vars(src), **data, "customer": None, "order": order_obj, "project": None})

                async def update_many(where, data):
                    superseded_calls.append((where, data))
                    return 0

                tx.quotelineitem.update = update
                tx.quotelineitem.update_many = update_many
                tx.activitylog.create = AsyncMock()
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=items)
        db.tx = MagicMock(return_value=Tx())
        db.order.find_unique = AsyncMock(return_value=order_obj)

        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync, \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            r = await self.call("POST", f"/api/quotes/groups/{GID}/send")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn("sentAt", writes[0])
        self.assertEqual(superseded_calls[0][0]["id"], {"not_in": [items[0].id]})
        sync.assert_awaited_once_with("ord-1")
        self.assertEqual(r.json()["reviewStage"], "quote_sent")

    async def test_accepting_sent_group_still_syncs_and_moves_order_to_quote_approved(self):
        self.as_(CUSTOMER)
        sent_time = SimpleNamespace()
        sent_items = [
            line(1, status="sent", sentAt=sent_time, orderId="ord-1", calculatedPrice=500.0, quantity=2),
            line(2, status="sent", sentAt=sent_time, orderId="ord-1", calculatedPrice=100.0, quantity=1),
        ]

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()
                tx.quotelineitem.update_many = AsyncMock(return_value=1)
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(side_effect=[sent_items, sent_items])
        db.tx = MagicMock(return_value=Tx())
        db.order.find_unique = AsyncMock(return_value=SimpleNamespace(id="ord-1", orderNumber="FW-1", status="placed", userId=CUSTOMER["id"], items=[], customer=None))

        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._assert_quote_owner", AsyncMock()), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync:
            r = await self.call("PATCH", f"/api/quotes/groups/{GID}/status", json={"status": "accepted"})

        self.assertEqual(r.status_code, 200, r.text)
        sync.assert_awaited_once()
        self.assertEqual(sync.await_args.args[0], "ord-1")
        self.assertEqual(sync.await_args.kwargs["new_status"], "quote_approved")
        self.assertEqual(sync.await_args.kwargs["accepted_lines"], sent_items)


class GroupCreateTests(_Base):
    async def test_one_post_is_one_group_and_tax_sums_to_the_group_gst(self):
        self.as_(STAFF)
        created = []

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def create(data, include=None):
                    created.append(data)
                    return SimpleNamespace(id=f"id-{len(created)}", **{k: v for k, v in data.items() if k not in ("customer", "order", "project", "material", "process", "machine")})

                tx.quotelineitem.create = create
                tx.quotelineitem.update_many = AsyncMock(return_value=0)  # earlier drafts superseded
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.tx = MagicMock(return_value=Tx())
        body = [{"calculatedPrice": 333.33, "quantity": 3, "status": "draft"},
                {"calculatedPrice": 111.11, "quantity": 1, "status": "draft"},
                {"calculatedPrice": 0.07, "quantity": 7, "status": "draft"}]
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            r = await self.call("POST", "/api/quotes/", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(len({d["quoteGroupId"] for d in created}), 1)
        subtotal = sum(b["calculatedPrice"] * b["quantity"] for b in body)
        self.assertAlmostEqual(sum(d["taxAmount"] for d in created), round(subtotal * DEFAULT_GST_RATE, 2), places=2)

    async def test_a_staff_quote_keeps_its_orientation_and_settings(self):
        """#369: staff quote lines dropped configJson, so a re-opened quote,
        the customer's quote page and the order lost the part's rotation; and
        engineSnapshotJson was stored as a JSON *string* (json.dumps)."""
        from prisma import Json
        self.as_(STAFF)
        created = []

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def create(data, include=None):
                    created.append(data)
                    return SimpleNamespace(id="id-1", **{k: v for k, v in data.items() if k not in ("customer", "order", "project")})

                tx.quotelineitem.create = create
                tx.quotelineitem.update_many = AsyncMock(return_value=0)  # earlier drafts superseded
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.tx = MagicMock(return_value=Tx())
        cfg = {"rotationXDeg": 90.0, "rotationYDeg": 0.0, "rotationZDeg": 45.0, "infillPercent": 30, "fileName": "gear.stl"}
        snap = {"engineVersion": "v2", "resolved": {"margin": 0.3}}
        body = [{"calculatedPrice": 100.0, "quantity": 1, "status": "draft", "configJson": cfg, "engineSnapshotJson": snap}]
        with patch("app.api.routes.quotes.db", db),              patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            r = await self.call("POST", "/api/quotes/", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        data = created[0]
        self.assertIsInstance(data["configJson"], Json)
        self.assertEqual(data["configJson"].data, cfg)
        self.assertIsInstance(data["engineSnapshotJson"].data, dict, "an object, not a JSON string")
        self.assertEqual(data["engineSnapshotJson"].data, snap)


class _Row(SimpleNamespace):
    """A row that dict() can read, like a Prisma model."""
    def __iter__(self):
        return iter(vars(self).items())


class QuoteCustomerTests(_Base):
    """#375: quotes showed no company (the serializer dropped it), and the
    builder attached customer-less quotes to the FIRST customer in the DB."""

    def test_the_serialized_customer_includes_the_company(self):
        from app.api.routes.quotes import _serialize_line_item
        item = _Row(id="q1", customer=SimpleNamespace(id="c1", name="Asha", email="a@x.com", company="Kestrel Labs"))
        self.assertEqual(_serialize_line_item(item)["customer"]["company"], "Kestrel Labs")

    async def _create(self, body, order=None, project=None, customer=None):
        self.as_(STAFF)
        created = []

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def create(data, include=None):
                    created.append(data)
                    return SimpleNamespace(id="id-1", **{k: v for k, v in data.items() if k not in ("customer", "order", "project")})

                tx.quotelineitem.create = create
                tx.quotelineitem.update_many = AsyncMock(return_value=0)  # earlier drafts superseded
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.tx = MagicMock(return_value=Tx())
        db.order.find_unique = AsyncMock(return_value=order)
        db.project.find_unique = AsyncMock(return_value=project)
        db.customer.find_unique = AsyncMock(return_value=customer)
        db.customer.create = AsyncMock(return_value=SimpleNamespace(id="44444444-4444-4444-4444-444444444444"))
        db.customer.update = AsyncMock()
        self.db = db
        with patch("app.api.routes.quotes.db", db),              patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            r = await self.call("POST", "/api/quotes/", json=body)
        self.assertEqual(r.status_code, 201, r.text)
        return created[0]

    async def test_a_quote_without_a_customer_takes_its_orders_customer(self):
        oid, cid = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
        data = await self._create([{"calculatedPrice": 10.0, "quantity": 1, "orderId": oid}],
                                  order=SimpleNamespace(id=oid, customerId=cid, status="placed"))
        self.assertEqual(data["customer"], {"connect": {"id": cid}})

    async def test_a_project_quote_takes_the_customer_with_the_projects_email(self):
        pid, cid = "11111111-1111-1111-1111-111111111112", "22222222-2222-2222-2222-222222222223"
        data = await self._create([{"calculatedPrice": 10.0, "quantity": 1, "projectId": pid}],
                                  project=SimpleNamespace(id=pid, customerEmail="lead@example.com"),
                                  customer=SimpleNamespace(id=cid))
        self.assertEqual(data["customer"], {"connect": {"id": cid}})

    async def test_an_offline_quote_saves_the_customer_staff_typed(self):
        """#371: offline customer details lived only in the page."""
        contact = {"name": "Ravi K", "email": "Ravi@Example.com", "company": "Shopfloor Co"}
        data = await self._create([{"calculatedPrice": 10.0, "quantity": 1, "customerContact": contact}])
        self.assertEqual(data["customer"], {"connect": {"id": "44444444-4444-4444-4444-444444444444"}})
        created = self.db.customer.create.call_args.kwargs["data"]
        self.assertEqual(created["email"], "ravi@example.com")
        self.assertEqual(created["company"], "Shopfloor Co")

    async def test_an_existing_customer_only_gets_its_empty_fields_filled(self):
        existing = SimpleNamespace(id="22222222-2222-2222-2222-222222222224", name="Ravi Kumar", company=None, phone="+91 1")
        contact = {"name": "R", "email": "ravi@example.com", "company": "Shopfloor Co", "phone": "+91 2"}
        data = await self._create([{"calculatedPrice": 10.0, "quantity": 1, "customerContact": contact}], customer=existing)
        self.assertEqual(data["customer"], {"connect": {"id": existing.id}})
        self.db.customer.create.assert_not_awaited()
        self.assertEqual(self.db.customer.update.call_args.kwargs["data"], {"company": "Shopfloor Co"})

    async def test_a_portal_quote_ignores_a_typed_contact(self):
        oid = "11111111-1111-1111-1111-111111111113"
        await self._create([{"calculatedPrice": 10.0, "quantity": 1, "orderId": oid,
                             "customerContact": {"email": "someone@else.com"}}],
                           order=SimpleNamespace(id=oid, customerId=None, status="placed"))
        self.db.customer.create.assert_not_awaited()

    async def test_an_unknown_customer_is_left_empty_never_guessed(self):
        data = await self._create([{"calculatedPrice": 10.0, "quantity": 1}])
        self.assertNotIn("customer", data)


class OrderSyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_accepting_a_group_prices_every_line_of_it(self):
        """Found end to end: accepting a 2-file quote against an order with no
        items yet priced only ONE line (1500 of 1600) -- the order charged
        less than the quote page showed."""
        from app.api.routes.quotes import _sync_order_pricing_from_quotes
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=SimpleNamespace(id="o1", items=[], deliveryCost=0.0))
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        db.order.update = AsyncMock()
        lines = [line(1, calculatedPrice=500.0, quantity=3, folderPath=None, orderId="o1"),
                 line(2, calculatedPrice=100.0, quantity=1, folderPath=None, orderId="o1")]
        with patch("app.api.routes.quotes.db", db):
            await _sync_order_pricing_from_quotes("o1", new_status="confirmed", accepted_lines=lines)
        data = db.order.update.await_args.kwargs["data"]
        self.assertEqual(data["subtotal"], 1600.0)
        self.assertEqual(data["status"], "confirmed")
        db.quotelineitem.find_many.assert_not_awaited()

    async def test_sync_prefers_active_sent_quote_group_over_stale_self_serve_lines(self):
        """When a staff-sent group excludes a part (or changes folderPath),
        syncing must price only that group rather than mixing older self-serve lines."""
        from datetime import datetime, timezone
        from app.api.routes.quotes import _sync_order_pricing_from_quotes

        db = MagicMock()
        order = SimpleNamespace(
            id="o1",
            status="placed",
            deliveryCost=40.0,
            items=[
                SimpleNamespace(id="oi-1", folderPath="uploads/bracket.stl", quoteLineId="self-1"),
                SimpleNamespace(id="oi-2", folderPath="uploads/broken.stl", quoteLineId="self-2"),
            ],
        )
        staff_line = SimpleNamespace(
            id="staff-1", quoteGroupId=GID, orderId="o1", status="sent",
            sentAt=datetime.now(timezone.utc), folderPath="uploads/bracket.stl",
            calculatedPrice=450.0, quantity=1,
        )
        old_self_1 = SimpleNamespace(
            id="self-1", quoteGroupId=None, orderId="o1", status="accepted",
            sentAt=None, folderPath="uploads/bracket.stl", calculatedPrice=100.0, quantity=1,
        )
        old_self_2 = SimpleNamespace(
            id="self-2", quoteGroupId=None, orderId="o1", status="accepted",
            sentAt=None, folderPath="uploads/broken.stl", calculatedPrice=200.0, quantity=1,
        )
        db.order.find_unique = AsyncMock(return_value=order)
        db.quotelineitem.find_many = AsyncMock(return_value=[staff_line, old_self_2, old_self_1])
        db.order.update = AsyncMock()
        db.orderitem.update = AsyncMock()

        with patch("app.api.routes.quotes.db", db):
            await _sync_order_pricing_from_quotes("o1")

        data = db.order.update.await_args.kwargs["data"]
        self.assertEqual(data["subtotal"], 450.0)
        self.assertEqual(data["taxAmount"], 81.0)
        self.assertEqual(data["totalAmount"], 571.0)
        self.assertEqual(db.orderitem.update.await_count, 1)
        self.assertEqual(db.orderitem.update.await_args.kwargs["where"], {"id": "oi-1"})
        self.assertEqual(db.orderitem.update.await_args.kwargs["data"]["quoteLineId"], "staff-1")


class SingleItemSendCompletenessTests(_Base):
    """#539: POST /api/quotes/{item_id}/send must not send a partial quote for a multi-part order.
    Paid means orders.paidAt (#503): these orders are unpaid unless a test sets it."""

    async def test_single_item_send_for_grouped_multipart_order_sends_whole_group(self):
        self.as_(STAFF)
        customer = SimpleNamespace(id="cust-1", name="Asha", email="asha@example.com", company="Acme")
        order_obj = SimpleNamespace(id="ord-1", orderNumber="ORD-1", status="placed", customer=customer, deliveryCost=40.0)
        item1 = line(1, status="draft", orderId="ord-1", quoteGroupId=GID, calculatedPrice=100.0, quantity=2, taxAmount=36.0, shippingPrice=40.0)
        item2 = line(2, status="draft", orderId="ord-1", quoteGroupId=GID, calculatedPrice=50.0, quantity=1, taxAmount=9.0, shippingPrice=40.0)
        group_items = [item1, item2]
        writes = []

        from test_quote_email_totals import _durable_notif_db

        updated_lines = []

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def update(where, data, include=None):
                    writes.append((where["id"], data))
                    src = next(i for i in group_items if i.id == where["id"])
                    upd = SimpleNamespace(**{**vars(src), **data, "customer": customer, "order": order_obj, "project": None})
                    updated_lines.append(upd)
                    return upd

                tx.quotelineitem.update = update
                tx.quotelineitem.update_many = AsyncMock()
                tx.activitylog.create = AsyncMock()
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=item1)
        db.quotelineitem.find_many = AsyncMock(return_value=group_items)
        db.order.find_unique = AsyncMock(return_value=order_obj)
        db.tx = MagicMock(return_value=Tx())

        with (
            patch("app.api.routes.quotes.db", db),
            _durable_notif_db(updated_lines, order=order_obj),
            patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync_mock,
            patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id, "status": str(i.status), "quoteGroupId": i.quoteGroupId}),
            patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True) as send_email,
            patch("app.services.email_identity.support_identity", AsyncMock(return_value=("s@example.com", "Support", "s@example.com"))),
        ):
            r = await self.call("POST", f"/api/quotes/{item1.id}/send")

        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual({wid for wid, _ in writes}, {item1.id, item2.id})
        sync_mock.assert_awaited_once_with("ord-1")
        send_email.assert_awaited_once()
        email_kw = send_email.await_args_list[0].kwargs
        self.assertEqual(email_kw["to"], "asha@example.com")
        self.assertIn("Rs.335.00", email_kw["body"])
        self.assertIn(f"/quote/{GID}", email_kw["body"])
        self.assertEqual(order_obj.status, "placed")

    async def test_single_item_send_for_ungrouped_multipart_order_fails_safely(self):
        self.as_(STAFF)
        item1 = line(1, status="draft", orderId="ord-1", quoteGroupId=None, calculatedPrice=100.0)
        order_obj = SimpleNamespace(
            id="ord-1",
            status="placed",
            items=[SimpleNamespace(id="oi-1"), SimpleNamespace(id="oi-2")],
        )
        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=item1)
        db.order.find_unique = AsyncMock(return_value=order_obj)
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        db.quotelineitem.update = AsyncMock()

        with (
            patch("app.api.routes.quotes.db", db),
            patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync_mock,
            patch("app.services.email.send_email_async", new_callable=AsyncMock) as send_email,
        ):
            r = await self.call("POST", f"/api/quotes/{item1.id}/send")

        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("Send the complete quote from the order page", r.json()["detail"])
        db.quotelineitem.update.assert_not_awaited()
        sync_mock.assert_not_awaited()
        send_email.assert_not_awaited()

    async def test_single_item_send_for_valid_single_part_order_succeeds(self):
        self.as_(STAFF)
        customer = SimpleNamespace(id="cust-1", name="Asha", email="asha@example.com", company=None)
        order_obj = SimpleNamespace(id="ord-1", status="placed", items=[SimpleNamespace(id="oi-1")], customer=customer,
                                    deliveryCost=40.0)
        item1 = line(1, status="draft", orderId="ord-1", quoteGroupId=None, calculatedPrice=150.0)
        updated_item = SimpleNamespace(**{**vars(item1), "status": "sent", "customer": customer, "order": order_obj, "project": None, "material": None, "machine": None, "process": None})

        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=item1)
        db.order.find_unique = AsyncMock(return_value=order_obj)
        db.quotelineitem.find_many = AsyncMock(return_value=[])
        db.quotelineitem.update = AsyncMock(return_value=updated_item)

        from test_quote_email_totals import _durable_notif_db

        with (
            patch("app.api.routes.quotes.db", db),
            _durable_notif_db(updated_item, order=order_obj),
            patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync_mock,
            patch("app.api.routes.quotes._serialize_line_item_required", return_value={"id": item1.id, "status": "sent"}),
            patch("app.services.notifications.channels.send_email_async", new_callable=AsyncMock, return_value=True) as send_email,
            patch("app.services.email_identity.support_identity", AsyncMock(return_value=("s@example.com", "Support", "s@example.com"))),
        ):
            r = await self.call("POST", f"/api/quotes/{item1.id}/send")

        self.assertEqual(r.status_code, 200, r.text)
        db.quotelineitem.update.assert_awaited_once()
        sync_mock.assert_awaited_once_with("ord-1")
        send_email.assert_awaited_once()
        self.assertIn(f"/quote/{item1.id}", send_email.await_args.kwargs["body"])
        # The order's total since #565: 150 + 18% GST (27) + the order's delivery (40).
        self.assertIn("Rs.217.00", send_email.await_args.kwargs["body"])

    async def test_single_part_send_refuses_a_paid_or_moved_on_order(self):
        """#539 review: the single-part path re-priced and emailed an
        in-production order. Same gate as the group send: 409, nothing written."""
        from datetime import datetime, timezone
        self.as_(STAFF)
        customer = SimpleNamespace(id="cust-1", name="Asha", email="asha@example.com", company=None)
        cases = [
            ("in_production", datetime.now(timezone.utc)),
            ("placed", datetime.now(timezone.utc)),  # paid but still placed
            ("pending_payment", None),
        ]
        for order_status, paid_at in cases:
            with self.subTest(status=order_status, paid=paid_at is not None):
                order_obj = SimpleNamespace(id="ord-1", status=order_status, paidAt=paid_at,
                                            items=[SimpleNamespace(id="oi-1")], customer=customer)
                item1 = line(1, status="draft", orderId="ord-1", quoteGroupId=None, calculatedPrice=999.0)
                db = MagicMock()
                db.quotelineitem.find_unique = AsyncMock(return_value=item1)
                db.order.find_unique = AsyncMock(return_value=order_obj)
                db.quotelineitem.find_many = AsyncMock(return_value=[])
                db.quotelineitem.update = AsyncMock()
                with (
                    patch("app.api.routes.quotes.db", db),
                    patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync_mock,
                    patch("app.services.email.send_email_async", new_callable=AsyncMock) as send_email,
                ):
                    r = await self.call("POST", f"/api/quotes/{item1.id}/send")

                self.assertEqual(r.status_code, 409, r.text)
                self.assertIn(order_status, r.json()["detail"])
                db.quotelineitem.update.assert_not_awaited()
                sync_mock.assert_not_awaited()
                send_email.assert_not_awaited()


class PersistedOrderBreakdownTests(_Base):
    async def test_get_quote_line_item_exposes_persisted_order_breakdown_without_recalculating(self):
        from app.api.routes.quotes import _serialize_line_item

        order_obj = SimpleNamespace(
            id="ord-1",
            orderNumber="FW-564",
            status="placed",
            subtotal=2000.0,
            taxAmount=360.0,
            deliveryCost=40.0,
            totalAmount=2400.0,
        )
        class _Row(SimpleNamespace):
            def __iter__(self):
                return iter(vars(self).items())

        ql = _Row(
            id="ql-1",
            status="sent",
            orderId="ord-1",
            order=order_obj,
            calculatedPrice=500.0,
            quantity=1,
            configJson={},
        )
        serialized = _serialize_line_item(ql)
        self.assertIsNotNone(serialized)
        self.assertNotIn("orderSummary", serialized)
        self.assertEqual(
            serialized["order"],
            {
                "id": "ord-1",
                "orderNumber": "FW-564",
                "status": "placed",
                "subtotal": 2000.0,
                "taxAmount": 360.0,
                "deliveryCost": 40.0,
                "totalAmount": 2400.0,
            },
        )


class OrderQuoteMutationGateTests(_Base):
    """#581: POST /api/quotes/ and PATCH /api/quotes/{item_id} must reject
    paid, in-production, or cancelled orders before mutating any quote rows."""

    async def test_create_quote_rejects_paid_in_production_or_cancelled_order(self):
        from datetime import datetime, timezone
        self.as_(STAFF)
        order_uuid = "11111111-1111-4111-8111-111111111111"
        for order_status, paid_at in [
            ("in_production", None),
            ("cancelled", None),
            ("quote_approved", None),
            ("placed", datetime.now(timezone.utc)),
        ]:
            with self.subTest(order_status=order_status, paid_at=paid_at):
                order_obj = SimpleNamespace(
                    id=order_uuid, status=order_status, paidAt=paid_at, customerId="cust-1"
                )
                db = MagicMock()
                db.order.find_unique = AsyncMock(return_value=order_obj)
                db.tx = MagicMock()
                with patch("app.api.routes.quotes.db", db):
                    r = await self.call(
                        "POST",
                        "/api/quotes/",
                        json=[{"orderId": order_uuid, "calculatedPrice": 250.0, "quantity": 1}],
                    )
                self.assertEqual(r.status_code, 409, r.text)
                self.assertIn(order_status, r.json()["detail"])
                db.tx.assert_not_called()

    async def test_create_quote_rejects_unknown_order_id_with_404(self):
        self.as_(STAFF)
        order_uuid = "11111111-1111-4111-8111-111111111112"
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=None)
        db.tx = MagicMock()
        with patch("app.api.routes.quotes.db", db):
            r = await self.call(
                "POST",
                "/api/quotes/",
                json=[{"orderId": order_uuid, "calculatedPrice": 250.0, "quantity": 1}],
            )
        self.assertEqual(r.status_code, 404, r.text)
        db.tx.assert_not_called()

    async def test_patch_quote_rejects_price_edit_on_paid_or_locked_order(self):
        from datetime import datetime, timezone
        self.as_(STAFF)
        order_uuid = "11111111-1111-4111-8111-111111111113"
        for order_status, paid_at in [
            ("in_production", None),
            ("cancelled", None),
            ("placed", datetime.now(timezone.utc)),
        ]:
            with self.subTest(order_status=order_status, paid_at=paid_at):
                order_obj = SimpleNamespace(id=order_uuid, status=order_status, paidAt=paid_at)
                draft_line = line(1, status="draft", orderId=order_uuid, order=order_obj)
                db = MagicMock()
                db.quotelineitem.find_unique = AsyncMock(return_value=draft_line)
                db.quotelineitem.update = AsyncMock()
                with patch("app.api.routes.quotes.db", db):
                    r = await self.call(
                        "PATCH",
                        f"/api/quotes/{draft_line.id}",
                        json={"calculatedPrice": 999.0},
                    )
                self.assertEqual(r.status_code, 409, r.text)
                self.assertIn(order_status, r.json()["detail"])
                db.quotelineitem.update.assert_not_awaited()

    async def test_patch_quote_rejects_linking_to_paid_or_locked_order(self):
        self.as_(STAFF)
        locked_order_uuid = "11111111-1111-4111-8111-111111111114"
        draft_line = line(1, status="draft", orderId=None, order=None)
        locked_order = SimpleNamespace(id=locked_order_uuid, status="cancelled", paidAt=None)
        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=draft_line)
        db.order.find_unique = AsyncMock(return_value=locked_order)
        db.quotelineitem.update = AsyncMock()
        with patch("app.api.routes.quotes.db", db):
            r = await self.call(
                "PATCH",
                f"/api/quotes/{draft_line.id}",
                json={"orderId": locked_order_uuid},
            )
        self.assertEqual(r.status_code, 409, r.text)
        db.quotelineitem.update.assert_not_awaited()

    async def test_patch_quote_rejects_non_price_fields_on_paid_or_locked_order(self):
        from datetime import datetime, timezone
        self.as_(STAFF)
        order_uuid = "11111111-1111-4111-8111-111111111115"
        for order_status, paid_at in [
            ("in_production", None),
            ("placed", datetime.now(timezone.utc)),
        ]:
            for payload in [
                {"internalNotes": "x"},
                {"status": "sent"},
                {"folderPath": "https://x/api/files/quote/other.stl"},
                {"quoteGroupId": "22222222-2222-4222-8222-222222222222"},
                {"projectId": "33333333-3333-4333-8333-333333333333"},
            ]:
                with self.subTest(order_status=order_status, paid_at=paid_at, payload=payload):
                    order_obj = SimpleNamespace(id=order_uuid, status=order_status, paidAt=paid_at)
                    draft_line = line(1, status="draft", orderId=order_uuid, order=order_obj)
                    db = MagicMock()
                    db.quotelineitem.find_unique = AsyncMock(return_value=draft_line)
                    db.quotelineitem.update = AsyncMock()
                    with (
                        patch("app.api.routes.quotes.db", db),
                        patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync_mock,
                    ):
                        r = await self.call("PATCH", f"/api/quotes/{draft_line.id}", json=payload)
                    self.assertEqual(r.status_code, 409, r.text)
                    db.quotelineitem.update.assert_not_awaited()
                    sync_mock.assert_not_awaited()

    async def test_sync_order_pricing_refuses_paid_or_locked_order_without_accepted_lines(self):
        from datetime import datetime, timezone
        from fastapi import HTTPException
        from app.api.routes.quotes import _sync_order_pricing_from_quotes

        for order_status, paid_at in [
            ("in_production", None),
            ("placed", datetime.now(timezone.utc)),
        ]:
            with self.subTest(order_status=order_status, paid_at=paid_at):
                order_obj = SimpleNamespace(id="ord-sync-1", orderNumber="FW-1", status=order_status, paidAt=paid_at, items=[])
                db = MagicMock()
                db.order.find_unique = AsyncMock(return_value=order_obj)
                db.order.update = AsyncMock()
                with patch("app.api.routes.quotes.db", db):
                    with self.assertRaises(HTTPException) as ctx:
                        await _sync_order_pricing_from_quotes("ord-sync-1")
                self.assertEqual(ctx.exception.status_code, 409)
                db.order.update.assert_not_awaited()

    async def test_placed_unpaid_order_allows_create_and_patch(self):
        self.as_(STAFF)
        order_uuid = "11111111-1111-4111-8111-111111111116"
        order_obj = SimpleNamespace(id=order_uuid, status="placed", paidAt=None, customerId="cust-1")

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()
                tx.quotelineitem.update_many = AsyncMock(return_value=0)
                tx.quotelineitem.create = AsyncMock(
                    return_value=SimpleNamespace(id="ql-new", quoteGroupId="g-1", status="draft", orderId=order_uuid)
                )
                return tx

            async def __aexit__(self, *a):
                return False

        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=order_obj)
        db.tx = MagicMock(return_value=Tx())
        with (
            patch("app.api.routes.quotes.db", db),
            patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}),
        ):
            r_post = await self.call(
                "POST",
                "/api/quotes/",
                json=[{"orderId": order_uuid, "calculatedPrice": 250.0, "quantity": 1}],
            )
        self.assertEqual(r_post.status_code, 201, r_post.text)

        draft_line = line(1, status="draft", orderId=order_uuid, order=order_obj)
        updated_line = line(1, status="draft", orderId=order_uuid, order=order_obj, internalNotes="ok")
        db_patch = MagicMock()
        db_patch.quotelineitem.find_unique = AsyncMock(return_value=draft_line)
        db_patch.quotelineitem.update = AsyncMock(return_value=updated_line)
        with (
            patch("app.api.routes.quotes.db", db_patch),
            patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()),
            patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}),
        ):
            r_patch = await self.call(
                "PATCH",
                f"/api/quotes/{draft_line.id}",
                json={"internalNotes": "ok"},
            )
        self.assertEqual(r_patch.status_code, 200, r_patch.text)
        db_patch.quotelineitem.update.assert_awaited_once()

    async def test_patch_customer_id_only_on_paid_or_locked_order_is_409(self):
        """customerId is a connection, not a price field: it used to skip the
        order check and still re-sync the paid order's totals."""
        from datetime import datetime, timezone
        self.as_(STAFF)
        order_uuid = "11111111-1111-4111-8111-111111111117"
        for order_status, paid_at in [("in_production", None), ("placed", datetime.now(timezone.utc))]:
            with self.subTest(order_status=order_status, paid_at=paid_at):
                order_obj = SimpleNamespace(id=order_uuid, status=order_status, paidAt=paid_at)
                accepted_line = line(1, status="accepted", orderId=order_uuid, order=order_obj)
                db = MagicMock()
                db.quotelineitem.find_unique = AsyncMock(return_value=accepted_line)
                db.quotelineitem.update = AsyncMock()
                with patch("app.api.routes.quotes.db", db), \
                     patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync_mock:
                    r = await self.call("PATCH", f"/api/quotes/{accepted_line.id}",
                                        json={"customerId": "44444444-4444-4444-8444-444444444444"})
                self.assertEqual(r.status_code, 409, r.text)
                db.quotelineitem.update.assert_not_awaited()
                sync_mock.assert_not_awaited()

    async def test_a_line_with_no_order_accepts_any_patch(self):
        """The order check needs an order: a standalone or project quote line
        is edited as before, whatever the field."""
        self.as_(STAFF)
        for payload in [
            {"internalNotes": "x"},
            {"status": "sent"},
            {"folderPath": "https://x/api/files/quote/other.stl"},
            {"quoteGroupId": "22222222-2222-4222-8222-222222222222"},
            {"projectId": "33333333-3333-4333-8333-333333333333"},
            {"customerId": "44444444-4444-4444-8444-444444444444"},
            {"calculatedPrice": 120.0},
        ]:
            with self.subTest(payload=payload):
                draft_line = line(1, status="draft", orderId=None, order=None)
                db = MagicMock()
                db.quotelineitem.find_unique = AsyncMock(return_value=draft_line)
                db.quotelineitem.update = AsyncMock(return_value=draft_line)
                db.order.find_unique = AsyncMock()
                with patch("app.api.routes.quotes.db", db), \
                     patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync_mock, \
                     patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
                    r = await self.call("PATCH", f"/api/quotes/{draft_line.id}", json=payload)
                self.assertEqual(r.status_code, 200, r.text)
                db.quotelineitem.update.assert_awaited_once()
                db.order.find_unique.assert_not_awaited()
                sync_mock.assert_not_awaited()

    async def test_reprice_still_refuses_an_order_past_placed_or_paid(self):
        """The backstop covers the plain re-price (no new_status, no
        accepted_lines) for every non-'placed' status, model_confirmed too."""
        from datetime import datetime, timezone
        from app.api.routes.quotes import _sync_order_pricing_from_quotes
        for order_status, paid_at in [
            ("model_confirmed", None), ("quote_approved", None), ("confirmed", None),
            ("in_production", None), ("placed", datetime.now(timezone.utc)),
        ]:
            with self.subTest(order_status=order_status, paid_at=paid_at):
                db = MagicMock()
                db.order.find_unique = AsyncMock(return_value=SimpleNamespace(
                    id="o1", status=order_status, paidAt=paid_at, items=[], deliveryCost=0.0))
                db.quotelineitem.find_many = AsyncMock(return_value=[line(1, orderId="o1")])
                db.order.update = AsyncMock()
                with patch("app.api.routes.quotes.db", db):
                    with self.assertRaises(HTTPException) as ctx:
                        await _sync_order_pricing_from_quotes("o1")
                self.assertEqual(ctx.exception.status_code, 409)
                db.quotelineitem.find_many.assert_not_awaited()
                db.order.update.assert_not_awaited()

    async def test_single_line_accept_still_moves_a_model_confirmed_or_quote_approved_order(self):
        """The single-line accept re-prices with new_status and no
        accepted_lines. _order_ready_for_accept allows 'model_confirmed' and
        'quote_approved', so the backstop must not turn that into a 409."""
        self.as_(STAFF)
        order_uuid = "11111111-1111-4111-8111-111111111118"
        for order_status in ("model_confirmed", "quote_approved", "placed"):
            with self.subTest(order_status=order_status):
                order_obj = SimpleNamespace(id=order_uuid, orderNumber="FW-9", status=order_status,
                                            paidAt=None, userId=None, items=[], deliveryCost=0.0)
                sent_line = line(1, status="sent", quoteGroupId=None, orderId=order_uuid, folderPath=None)
                tx = MagicMock()
                tx.quotelineitem.update_many = AsyncMock(return_value=1)
                tx.order.find_unique = AsyncMock(return_value=order_obj)
                tx.quotelineitem.find_many = AsyncMock(return_value=[sent_line])
                tx.order.update = AsyncMock()
                tx.orderitem.update = AsyncMock()

                class Tx:
                    async def __aenter__(self):
                        return tx

                    async def __aexit__(self, *a):
                        return False

                db = MagicMock()
                db.quotelineitem.find_unique = AsyncMock(return_value=sent_line)
                db.order.find_unique = AsyncMock(return_value=order_obj)
                db.tx = MagicMock(return_value=Tx())
                with patch("app.api.routes.quotes.db", db), \
                     patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
                    r = await self.call("PATCH", f"/api/quotes/{sent_line.id}/status", json={"status": "accepted"})
                self.assertEqual(r.status_code, 200, r.text)
                tx.order.update.assert_awaited_once()
                self.assertEqual(tx.order.update.await_args.kwargs["data"]["status"], "quote_approved")


if __name__ == "__main__":
    unittest.main()
