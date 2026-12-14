"""#566: accepting a quote that has no order asks for Courier or Pickup.

Before: the quote page and email added the heaviest single part's shipping,
and accepting created the order with pickup and Rs 0 delivery, so the
customer paid less than they were quoted. Now the customer chooses when they
accept, the server prices courier on the parts' combined weight (the rule
checkout uses), and the order charges what the quote page showed for that
choice. Mocked DB, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes import quotes  # noqa: E402
from app.api.routes.auth import get_current_user  # noqa: E402
from app.services.money import to_paise  # noqa: E402
from app.services.orders import create_order_from_quote_lines  # noqa: E402
from main import app  # noqa: E402

GID = "99999999-9999-9999-9999-999999999999"
CUSTOMER = {"id": "33333333-3333-3333-3333-333333333333", "email": "owner@example.com", "role": "customer"}
ADDRESS = {"line1": "12 MG Road", "city": "Bengaluru", "state": "Karnataka", "postalCode": "560001"}


def line(i, grams, **kw):
    base = dict(
        id=f"0000000{i}-0000-0000-0000-000000000000", quoteGroupId=GID, status="sent",
        orderId=None, projectId=None, customerId=None, sentAt=None,
        calculatedPrice=500.0, calculatedPricePaise=50000, quantity=1,
        taxAmount=90.0, shippingPrice=40.0, filamentGrams=grams,
        expiresAt=None, dfmScore=None, dfmVerdict=None, dfmAnalysisJson=None,
        engineSnapshotJson=None, internalNotes=None, geometryHash=None, configJson={},
        color=None, material=None, process=None, folderPath=None, uploadedFileId=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


# The issue's example: three parts of 200 g, 300 g and 500 g.
LINES = [line(1, 200.0), line(2, 300.0), line(3, 500.0)]
# 1,000 g x 1.2 packaging = 1.2 kg x Rs 80 = Rs 96. The heaviest part alone
# (500 g -> 0.6 kg -> Rs 48) is what the page used to show.
COMBINED_COURIER = 96.0


class QuotePageTests(unittest.IsolatedAsyncioTestCase):
    async def test_shipping_is_the_combined_weight_not_the_heaviest_part(self):
        totals = await quotes._quote_totals([quotes._totals_view(x) for x in LINES])
        self.assertEqual(totals["shippingPrice"], COMBINED_COURIER)
        self.assertTrue(totals["shippingIfDelivered"])
        self.assertEqual(totals["subtotal"], 1500.0)
        self.assertEqual(totals["taxAmount"], 270.0)
        self.assertEqual(totals["total"], 1866.0)
        self.assertEqual(totals["pickupTotal"], 1770.0)

    async def test_quantity_counts_toward_the_weight(self):
        totals = await quotes._quote_totals([quotes._totals_view(line(1, 500.0, quantity=2))])
        self.assertEqual(totals["shippingPrice"], COMBINED_COURIER)

    async def test_the_email_gives_the_delivered_and_the_pickup_figure(self):
        text = quotes._quote_price_text(await quotes._quote_totals([quotes._totals_view(x) for x in LINES]))
        self.assertIn("Rs.1866.00 delivered", text)
        self.assertIn("Rs.96.00 shipping", text)
        self.assertIn("Rs.1770.00 if you collect it", text)

    async def test_an_order_quote_email_shows_one_figure(self):
        text = quotes._quote_price_text({"total": 1920.0, "shippingPrice": 150.0, "pickupTotal": 1770.0,
                                         "shippingIfDelivered": False})
        self.assertEqual(text, "Rs.1920.00")


class SavedAddressTests(unittest.TestCase):
    def test_the_quote_carries_the_customers_saved_address_for_the_delivery_form(self):
        class _Row(SimpleNamespace):
            def __iter__(self):
                return iter(vars(self).items())

        customer = SimpleNamespace(id="c1", name="Jane", email="j@example.com", company=None,
                                   address="5 Park St", city="Pune", state="MH", pincode="411001")
        out = quotes._serialize_line_item(_Row(id="q1", customer=customer))["customer"]
        self.assertEqual((out["address"], out["city"], out["state"], out["pincode"]),
                         ("5 Park St", "Pune", "MH", "411001"))


class _Http(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        app.dependency_overrides[get_current_user] = lambda: CUSTOMER

    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)

    async def accept(self, body, url=f"/api/quotes/groups/{GID}/status", lines=LINES):
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=list(lines))
        db.quotelineitem.find_unique = AsyncMock(return_value=lines[0])
        db.quotelineitem.update = AsyncMock()
        db.tx = MagicMock()
        db.tx.return_value.__aenter__ = AsyncMock(return_value=MagicMock(quotelineitem=MagicMock(update=AsyncMock())))
        db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        with patch.object(quotes, "db", db), \
             patch.object(quotes, "_assert_quote_owner", AsyncMock()), \
             patch.object(quotes, "_serialize_line_item", lambda i, **k: {"id": i.id}), \
             patch("app.services.orders.create_order_from_quote_lines", AsyncMock()) as create_order:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                r = await c.patch(url, json={"status": "accepted", **body})
        return r, create_order


class AcceptTests(_Http):
    async def test_accepting_without_a_delivery_choice_is_refused(self):
        r, create_order = await self.accept({})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("Courier or Pickup", r.json()["detail"])
        create_order.assert_not_awaited()

    async def test_courier_without_an_address_is_refused(self):
        r, create_order = await self.accept({"delivery": {"method": "courier"}})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("address", r.json()["detail"])
        create_order.assert_not_awaited()

    async def test_courier_with_a_blank_pin_code_is_refused(self):
        r, create_order = await self.accept({"delivery": {"method": "courier", "address": {**ADDRESS, "postalCode": "  "}}})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("PIN code", r.json()["detail"])
        create_order.assert_not_awaited()

    async def test_courier_charges_the_combined_weight_and_ships_to_the_address(self):
        r, create_order = await self.accept({"delivery": {"method": "courier", "address": ADDRESS}})
        self.assertEqual(r.status_code, 200, r.text)
        kw = create_order.await_args.kwargs
        self.assertEqual(kw["delivery_method"], "standard")
        self.assertEqual(kw["delivery_cost"], COMBINED_COURIER)
        self.assertEqual(kw["estimated_days"], 7)
        self.assertTrue(kw["delivery_chosen"])
        self.assertEqual(kw["delivery_address"]["deliveryLine1"], "12 MG Road")
        self.assertEqual(kw["delivery_address"]["deliveryPincode"], "560001")
        self.assertEqual(kw["delivery_address"]["deliveryCountry"], "India")
        self.assertNotIn("contactEmail", kw["delivery_address"], "only the address, never the contact fields")

    async def test_pickup_is_free_and_needs_no_address(self):
        r, create_order = await self.accept({"delivery": {"method": "pickup"}})
        self.assertEqual(r.status_code, 200, r.text)
        kw = create_order.await_args.kwargs
        self.assertEqual((kw["delivery_method"], kw["delivery_cost"], kw["delivery_address"]), ("pickup", 0.0, None))

    async def test_a_stale_shipping_figure_is_a_conflict(self):
        r, create_order = await self.accept({"delivery": {"method": "courier", "address": ADDRESS,
                                                          "expectedDeliveryCostPaise": 4800}})
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("96.00", r.json()["detail"])
        create_order.assert_not_awaited()

    async def test_the_figure_the_page_showed_is_accepted(self):
        r, create_order = await self.accept({"delivery": {"method": "courier", "address": ADDRESS,
                                                          "expectedDeliveryCostPaise": to_paise(COMBINED_COURIER)}})
        self.assertEqual(r.status_code, 200, r.text)
        create_order.assert_awaited_once()

    async def test_the_single_line_endpoint_also_asks(self):
        single = [line(1, 200.0, quoteGroupId=None)]
        url = f"/api/quotes/{single[0].id}/status"
        r, create_order = await self.accept({}, url=url, lines=single)
        self.assertEqual(r.status_code, 400, r.text)
        create_order.assert_not_awaited()
        r, create_order = await self.accept({"delivery": {"method": "courier", "address": ADDRESS}}, url=url, lines=single)
        self.assertEqual(r.status_code, 200, r.text)
        # 200 g x 1.2 = 0.24 kg x Rs 80 = Rs 19.20, below the Rs 40 minimum.
        self.assertEqual(create_order.await_args.kwargs["delivery_cost"], 40.0)


class _Tx:
    def __init__(self, tx):
        self.tx = tx

    async def __aenter__(self):
        return self.tx

    async def __aexit__(self, *a):
        return False


def _order_db(existing_order=None, in_order=()):
    """A mock DB for the real create_order_from_quote_lines; returns it and
    the dict the order was created or updated with."""
    written = {}
    by_id = {x.id: x for x in LINES}
    db = MagicMock()
    db.quotelineitem.find_unique = AsyncMock(side_effect=lambda where, include=None: by_id[where["id"]])
    db.quotelineitem.update = AsyncMock()
    db.orderitem.find_first = AsyncMock(return_value=None)
    db.order.find_first = AsyncMock(return_value=existing_order)
    db.user.find_unique = AsyncMock(return_value=None)
    db.project.find_unique = AsyncMock(return_value=None)

    async def create(data):
        written.update(data)
        return SimpleNamespace(id="ord-new", **data)

    db.order.create = AsyncMock(side_effect=create)
    db.order.update = AsyncMock(return_value=SimpleNamespace(id="ord-new", orderNumber="FW-1", items=[]))

    tx = MagicMock()
    tx.order.update = AsyncMock(side_effect=lambda where, data: (
        SimpleNamespace(id=where["id"], subtotal=(existing_order.subtotal + data["subtotal"]["increment"]))
        if "increment" in str(data.get("subtotal")) else written.update(data) or SimpleNamespace(id=where["id"])
    ))
    tx.orderitem.find_many = AsyncMock(return_value=list(in_order))
    db.tx = MagicMock(return_value=_Tx(tx))
    return db, written


async def _create_order(db, kwargs):
    with patch("app.services.orders.db", db), \
         patch("app.services.config.get_config", AsyncMock(return_value={"settings": {}})), \
         patch("app.services.orders.resolve_file_names", AsyncMock(return_value={})), \
         patch("app.services.orders._promote_quote_files", AsyncMock()):
        return await create_order_from_quote_lines([x.id for x in LINES], **kwargs)


class PaidMatchesQuotedTests(_Http):
    """The issue's acceptance test: the emailed total, the quote page total
    and the charged amount are equal, for courier and for pickup."""

    async def _quoted_and_charged(self, delivery):
        totals = await quotes._quote_totals([quotes._totals_view(x) for x in LINES])
        email = quotes._quote_price_text(totals)
        r, create_order = await self.accept({"delivery": delivery})
        self.assertEqual(r.status_code, 200, r.text)
        db, written = _order_db()
        result = await _create_order(db, create_order.await_args.kwargs)
        return totals, email, written, result

    async def test_courier(self):
        totals, email, written, result = await self._quoted_and_charged({"method": "courier", "address": ADDRESS})
        self.assertEqual(written["totalAmount"], totals["total"])
        self.assertEqual(written["totalAmountPaise"], to_paise(totals["total"]))
        self.assertEqual(written["deliveryCost"], totals["shippingPrice"])
        self.assertEqual(written["deliveryMethod"], "standard")
        self.assertEqual(written["deliveryCity"], "Bengaluru")
        self.assertEqual(result["totalAmount"], totals["total"])
        self.assertIn(f"Rs.{written['totalAmount']:.2f} delivered", email)

    async def test_pickup(self):
        totals, email, written, result = await self._quoted_and_charged({"method": "pickup"})
        self.assertEqual(written["totalAmount"], totals["pickupTotal"])
        self.assertEqual(written["deliveryCost"], 0.0)
        self.assertEqual(written["deliveryMethod"], "pickup")
        self.assertIn(f"Rs.{written['totalAmount']:.2f} if you collect it", email)


class MergeIntoOpenOrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_an_open_project_order_takes_the_choice_and_ships_everything_in_one_box(self):
        """A project's earlier accepted quote is still unpaid: this accept
        merges into that order. Its shipping becomes courier on the weight of
        the old part and the three new ones, not its old pickup Rs 0."""
        existing = SimpleNamespace(id="ord-open", subtotal=1000.0, deliveryCost=0.0, deliveryMethod="pickup",
                                   billingName=None, contactEmail=None)
        old_part = SimpleNamespace(quantity=1, reviewReason=None, quoteLine=SimpleNamespace(filamentGrams=1000.0))
        db, written = _order_db(existing_order=existing, in_order=[old_part])
        kwargs = quotes._delivery_for_accept(quotes.QuoteAcceptDelivery(method="courier", address=ADDRESS), LINES)
        await _create_order(db, {"project_id": "p1", "initial_status": "pending_payment", **kwargs})
        # 2,000 g x 1.2 = 2.4 kg x Rs 80 = Rs 192
        self.assertEqual(written["deliveryCost"], 192.0)
        self.assertEqual(written["deliveryMethod"], "standard")
        self.assertEqual(written["deliveryLine1"], "12 MG Road")
        subtotal = 2500.0
        self.assertEqual(written["totalAmount"], round(subtotal + round(subtotal * 0.18, 2) + 192.0, 2))

    async def test_without_a_choice_the_open_order_keeps_its_delivery(self):
        existing = SimpleNamespace(id="ord-open", subtotal=1000.0, deliveryCost=50.0, deliveryMethod="standard",
                                   billingName=None, contactEmail=None)
        db, written = _order_db(existing_order=existing)
        await _create_order(db, {"project_id": "p1", "initial_status": "pending_payment"})
        self.assertNotIn("deliveryCost", written)
        self.assertEqual(written["totalAmount"], round(2500.0 + 450.0 + 50.0, 2))


if __name__ == "__main__":
    unittest.main()
