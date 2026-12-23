"""#563: the quote-ready emails show what the customer will pay.

The single-line email said the price of one unit; the group email left out an
order's delivery cost and summed per-line tax. Both now use _quote_totals, the
same total the customer's quote page shows (GET /api/quotes/groups/{id}).
Mocked DB, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.api.routes import quotes  # noqa: E402

STAFF = {"id": "55555555-5555-5555-5555-555555555555", "email": "staff@example.com", "role": "internal"}
GID = "99999999-9999-9999-9999-999999999999"


def row(i=1, **kw):
    base = dict(id=f"0000000{i}-0000-0000-0000-000000000000", quoteGroupId=GID, status="draft",
                orderId=None, projectId=None, customerId=None, sentAt=None,
                calculatedPrice=500.0, quantity=3, taxAmount=270.0, shippingPrice=40.0,
                customer=None, order=None, project=None, material=SimpleNamespace(name="PLA"))
    base.update(kw)
    return SimpleNamespace(**base)


def _email_patches():
    send = AsyncMock(return_value=True)
    return send, (
        patch("app.services.email.send_email_async", send),
        patch("app.services.notifications.channels.send_email_async", send),
        patch("app.services.email_identity.support_identity",
              AsyncMock(return_value=("quotes@example.com", "Fracktal", "quotes@example.com"))),
    )


def _durable_notif_db(quote_or_items, order=None):
    """In-memory mock db for publish_quote_event + process_event + resolve_recipients."""
    from contextlib import ExitStack

    ndb = MagicMock()
    created_events = {}

    async def create_event(data):
        clean_data = dict(data)
        pj = clean_data.get("payloadJson")
        if hasattr(pj, "data"):
            clean_data["payloadJson"] = pj.data
        evt = SimpleNamespace(
            id=f"evt-{len(created_events) + 1}",
            processedAt=None,
            **clean_data,
        )
        created_events[evt.id] = evt
        return evt

    async def find_event(where):
        if "id" in where:
            return created_events.get(where["id"])
        if "dedupeKey" in where:
            return next((e for e in created_events.values() if getattr(e, "dedupeKey", None) == where["dedupeKey"]), None)
        return None

    ndb.notificationevent.create = AsyncMock(side_effect=create_event)
    ndb.notificationevent.find_unique = AsyncMock(side_effect=find_event)
    ndb.notificationevent.update_many = AsyncMock(return_value=1)
    ndb.notificationevent.update = AsyncMock()
    ndb.notification.find_many = AsyncMock(return_value=[])
    ndb.notification.create = AsyncMock(return_value=SimpleNamespace(id="notif-1"))
    ndb.notificationdelivery.find_first = AsyncMock(return_value=None)
    ndb.notificationdelivery.create = AsyncMock(
        side_effect=lambda data: SimpleNamespace(
            id="del-1",
            status="pending",
            channel=data.get("channel", "email"),
            destination=data.get("destination", "jane@example.com"),
            attemptCount=0,
            sentAt=None,
        )
    )
    ndb.notificationdelivery.update = AsyncMock()
    ndb.notificationdelivery.update_many = AsyncMock(return_value=1)

    if isinstance(quote_or_items, list):
        ndb.quotelineitem.find_unique = AsyncMock(
            side_effect=lambda where, include=None: next((i for i in quote_or_items if i.id == where["id"]), None)
        )
    else:
        ndb.quotelineitem.find_unique = AsyncMock(return_value=quote_or_items)
    ndb.order.find_unique = AsyncMock(return_value=order)

    stack = ExitStack()
    stack.enter_context(patch("app.services.notifications.events.db", ndb))
    stack.enter_context(patch("app.services.notifications.dispatcher.db", ndb))
    stack.enter_context(patch("app.services.notifications.recipients.db", ndb))
    return stack


class QuoteTotalsTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_line_on_its_own_is_unit_times_quantity_plus_its_tax_and_shipping(self):
        totals = await quotes._quote_totals([quotes._totals_view(row())])
        # No weight on the line: courier is the Rs 40 minimum, if delivered (#566).
        self.assertEqual(totals, {"subtotal": 1500.0, "taxAmount": 270.0, "shippingPrice": 40.0, "total": 1810.0,
                                  "shippingIfDelivered": True, "pickupTotal": 1770.0})

    async def test_an_order_quote_uses_the_orders_delivery_cost_and_gst(self):
        db = MagicMock()
        db.order.find_unique = AsyncMock(return_value=SimpleNamespace(id="ord-1", deliveryCost=150.0))
        with patch.object(quotes, "db", db):
            totals = await quotes._quote_totals([quotes._totals_view(row(orderId="ord-1", shippingPrice=0.0))])
        # 1500 + 18% GST (270) + the order's delivery (150)
        self.assertEqual(totals, {"subtotal": 1500.0, "taxAmount": 270.0, "shippingPrice": 150.0, "total": 1920.0,
                                  "shippingIfDelivered": False, "pickupTotal": 1770.0})

    async def test_preloaded_order_delivery_cost_keeps_the_order_quote_shape(self):
        order = SimpleNamespace(id="ord-1", deliveryCost=150.0)
        totals = await quotes._quote_totals([
            quotes._totals_view(row(orderId="ord-1", order=order, shippingPrice=0.0))
        ])
        self.assertEqual(totals["total"], 1920.0)
        self.assertFalse(totals["shippingIfDelivered"])


class SingleLineEmailTests(unittest.IsolatedAsyncioTestCase):
    async def _send(self, updated, order=None):
        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=row(status="draft"))
        db.quotelineitem.update = AsyncMock(return_value=updated)
        db.order.find_unique = AsyncMock(return_value=order)
        send, (p_send, p_chan_send, p_identity) = _email_patches()
        with patch.object(quotes, "db", db), _durable_notif_db(updated, order=order), p_send, p_chan_send, p_identity, \
             patch.object(quotes, "_sync_order_pricing_from_quotes", AsyncMock()), \
             patch.object(quotes, "_serialize_line_item_required", lambda i, **k: {"id": i.id}):
            result = await quotes.send_quote_line_item(updated.id, current_user=STAFF)
        self.assertTrue(result["emailSent"])
        return send.await_args.kwargs["body"]

    async def test_the_email_shows_the_total_not_one_units_price(self):
        customer = SimpleNamespace(email="jane@example.com", name="Jane", company=None)
        body = await self._send(row(status="sent", customer=customer))
        self.assertIn("Rs.1810.00", body)  # 500 x 3 + 270 tax + 40 shipping
        self.assertNotIn("Rs.500.00", body)

    async def test_an_order_quote_email_includes_the_orders_delivery_cost(self):
        customer = SimpleNamespace(email="jane@example.com", name="Jane", company=None)
        updated = row(status="sent", customer=customer, orderId="ord-1", shippingPrice=0.0)
        body = await self._send(updated, order=SimpleNamespace(id="ord-1", deliveryCost=150.0))
        self.assertIn("Rs.1920.00", body)  # 1500 + 270 GST + 150 delivery


class GroupEmailTests(unittest.IsolatedAsyncioTestCase):
    async def test_an_order_group_email_shows_the_orders_total(self):
        """Lines 500 x 2 and 150 x 1 on an order with Rs 40 delivery: the order
        charges 1150 + 207 GST + 40 = 1397, and the email must say the same.
        It used to add the lines' own tax and shipping instead."""
        items = [
            row(1, orderId="ord-1", folderPath="uploads/a.stl", calculatedPrice=500.0, quantity=2,
                taxAmount=18.0, shippingPrice=0.0),
            row(2, orderId="ord-1", folderPath="uploads/b.stl", calculatedPrice=150.0, quantity=1,
                taxAmount=18.0, shippingPrice=0.0),
        ]
        customer = SimpleNamespace(email="jane@example.com", name="Jane", company=None)
        order_obj = SimpleNamespace(id="ord-1", status="placed", reviewBeforePayment=True, deliveryCost=40.0,
                                    paidAt=None, items=[], customer=customer)
        updated_lines = []

        class Tx:
            async def __aenter__(self):
                tx = MagicMock()

                async def update(where, data, include=None):
                    src = next(i for i in items if i.id == where["id"])
                    upd = SimpleNamespace(**{**vars(src), **data, "customer": customer, "order": order_obj})
                    updated_lines.append(upd)
                    return upd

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
        send, (p_send, p_chan_send, p_identity) = _email_patches()
        with patch.object(quotes, "db", db), _durable_notif_db(updated_lines, order=order_obj), p_send, p_chan_send, p_identity, \
             patch.object(quotes, "_sync_order_pricing_from_quotes", AsyncMock()), \
             patch.object(quotes, "_serialize_line_item", side_effect=lambda i, **k: {"id": i.id}):
            await quotes.send_quote_group(GID, current_user=STAFF)

        body = send.await_args.kwargs["body"]
        self.assertIn("Rs.1397.00", body)


class OrderTotalOnTheLineTests(unittest.TestCase):
    """#564: the staff quote page shows the order's total next to one part of
    it, so a line's serialized order carries totalAmount."""

    def test_the_serialized_order_includes_its_total(self):
        class _Row(SimpleNamespace):
            def __iter__(self):
                return iter(vars(self).items())

        item = _Row(id="q1", order=SimpleNamespace(id="ord-1", orderNumber="FW-1", status="placed", totalAmount=1920.0))
        self.assertEqual(quotes._serialize_line_item(item)["order"]["totalAmount"], 1920.0)


if __name__ == "__main__":
    unittest.main()
