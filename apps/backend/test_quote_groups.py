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


class _Row(SimpleNamespace):
    """A row that dict() can read, like a Prisma model."""
    def __iter__(self):
        return iter(vars(self).items())


def line(i, **kw):
    base = dict(id=f"0000000{i}-0000-0000-0000-000000000000", quoteGroupId=GID, status="sent",
                orderId=None, projectId=None, customerId=None, sentAt=None,
                calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0)
    base.update(kw)
    return _Row(**base)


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
            await self.call("PATCH", f"/api/quotes/groups/{GID}/status", json={"status": "accepted"})
        create_order.assert_awaited_once()
        self.assertEqual(create_order.await_args.args[0], [GID])


class GroupSendTests(_Base):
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
                                  order=SimpleNamespace(id=oid, customerId=cid))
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
                           order=SimpleNamespace(id=oid, customerId=None))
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


class QuoteChargesTests(unittest.IsolatedAsyncioTestCase):
    async def test_quote_charges_with_order_delivery(self):
        from app.api.routes.quotes import _quote_charges
        order = _Row(id="ord-1", status="placed", deliveryCost=65.0)
        items = [
            _Row(id="q1", calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0, orderId="ord-1", order=order),
            _Row(id="q2", calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0, orderId="ord-1", order=order),
        ]
        tax, shipping = await _quote_charges(items, 200.0)
        self.assertEqual(shipping, 65.0, "Authoritative order deliveryCost applied once")
        self.assertEqual(tax, 36.0, "GST on subtotal")

    async def test_left_out_parts_order_delivery(self):
        """#480/#484: GST is on all quote lines (including left-out parts),
        while shipping comes from the order covering only parts still in it."""
        from app.api.routes.quotes import _quote_charges
        # Order contains only 2 parts (1 was left out), deliveryCost is 50.0
        order = _Row(id="ord-1", status="placed", deliveryCost=50.0)
        # Quote group has 3 parts (total subtotal 300.0)
        items = [
            _Row(id="q1", calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0, orderId="ord-1", order=order),
            _Row(id="q2", calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0, orderId="ord-1", order=order),
            _Row(id="q3", calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0, orderId="ord-1", order=order),
        ]
        tax, shipping = await _quote_charges(items, 300.0)
        self.assertEqual(tax, 54.0, "GST calculated across all 3 quote lines")
        self.assertEqual(shipping, 50.0, "Shipping taken from order covering remaining parts")

    async def test_pre_checkout_zero_shipping_falls_back_to_line_shipping(self):
        """confirm_order writes deliveryCost = 0 for pre-checkout (model_confirmed) orders.
        _quote_charges must not treat this as 0 shipping, but fall back to the quote's shipping."""
        from app.api.routes.quotes import _quote_charges
        order = _Row(id="ord-pre", status="model_confirmed", deliveryCost=0.0)
        items = [
            _Row(id="q1", calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0, orderId="ord-pre", order=order),
            _Row(id="q2", calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0, orderId="ord-pre", order=order),
        ]
        tax, shipping = await _quote_charges(items, 200.0)
        self.assertEqual(shipping, 40.0, "Falls back to quote line shipping for pre-checkout orders")
        self.assertEqual(tax, 36.0)

    async def test_post_checkout_pickup_returns_zero_shipping(self):
        """When an order has been placed with pickup, deliveryCost = 0 is intentional."""
        from app.api.routes.quotes import _quote_charges
        order = _Row(id="ord-placed", status="placed", deliveryCost=0.0)
        items = [
            _Row(id="q1", calculatedPrice=100.0, quantity=1, taxAmount=18.0, shippingPrice=40.0, orderId="ord-placed", order=order),
        ]
        tax, shipping = await _quote_charges(items, 100.0)
        self.assertEqual(shipping, 0.0, "Pickup on placed order charges 0 shipping")
        self.assertEqual(tax, 18.0)


class CustomerQuotesListingTests(_Base):
    async def test_legacy_quote_card_id_is_item_id_not_order_id(self):
        """Legacy quotes (without quoteGroupId) with an orderId must keep item.id
        as their card ID so the card routes to /quote/<item.id> instead of a 404."""
        self.as_(CUSTOMER)
        legacy_item = line(1, id="item-legacy-1", quoteGroupId=None, orderId="ord-999",
                           order=_Row(id="ord-999", orderNumber="FW-999", status="placed", deliveryCost=50.0, items=[]))
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[legacy_item])
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.resolve_file_names", AsyncMock(return_value={})):
            r = await self.call("GET", "/api/customers/quotes")
        self.assertEqual(r.status_code, 200)
        quotes = r.json()["quotes"]
        self.assertEqual(len(quotes), 1)
        self.assertEqual(quotes[0]["id"], "item-legacy-1", "Card ID must be item.id, never orderId")
        self.assertEqual(quotes[0]["shippingPrice"], 50.0)
        self.assertEqual(quotes[0]["totalAmount"], 168.0)

    async def test_separate_quotes_for_same_order_are_not_merged(self):
        """Separate quote groups created for the same order must remain distinct cards."""
        self.as_(CUSTOMER)
        order = _Row(id="ord-shared", orderNumber="FW-SHARED", status="placed", deliveryCost=60.0, items=[])
        g1_item = line(1, id="g1-line", quoteGroupId="group-1", orderId="ord-shared", order=order)
        g2_item = line(2, id="g2-line", quoteGroupId="group-2", orderId="ord-shared", order=order)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[g1_item, g2_item])
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.resolve_file_names", AsyncMock(return_value={})):
            r = await self.call("GET", "/api/customers/quotes")
        self.assertEqual(r.status_code, 200)
        quotes = r.json()["quotes"]
        self.assertEqual(len(quotes), 2, "Separate quote groups must NOT be merged into one card")
        ids = {q["id"] for q in quotes}
        self.assertEqual(ids, {"group-1", "group-2"})

    async def test_multipart_quote_card_returns_canonical_totals(self):
        """list_my_quotes returns authoritative subtotal, taxAmount, shippingPrice, and totalAmount."""
        self.as_(CUSTOMER)
        order = _Row(id="ord-multi", orderNumber="FW-MULTI", status="placed", deliveryCost=70.0, items=[])
        l1 = line(1, id="l1", quoteGroupId="grp-m", calculatedPrice=150.0, quantity=2, orderId="ord-multi", order=order)
        l2 = line(2, id="l2", quoteGroupId="grp-m", calculatedPrice=200.0, quantity=1, orderId="ord-multi", order=order)
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[l1, l2])
        with patch("app.api.routes.customer.db", db), \
             patch("app.api.routes.customer.resolve_file_names", AsyncMock(return_value={})):
            r = await self.call("GET", "/api/customers/quotes")
        self.assertEqual(r.status_code, 200)
        quotes = r.json()["quotes"]
        self.assertEqual(len(quotes), 1)
        card = quotes[0]
        # subtotal: 150*2 + 200*1 = 500
        # tax: round(500 * 0.18, 2) = 90
        # shipping: 70
        # total: 500 + 90 + 70 = 660
        self.assertEqual(card["subtotal"], 500.0)
        self.assertEqual(card["taxAmount"], 90.0)
        self.assertEqual(card["shippingPrice"], 70.0)
        self.assertEqual(card["totalAmount"], 660.0)
        self.assertEqual(card["fileName"], "Project (2 files)")


if __name__ == "__main__":
    unittest.main()
