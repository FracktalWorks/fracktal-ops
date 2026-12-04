"""#321: "Confirm" meant three things on one OrderStatus value.

model_confirmed -- the customer confirmed a part's configuration
quote_approved  -- the customer approved a staff-sent quotation
confirmed       -- staff confirmed a placed order

Pins which action writes which status, and that sending a quote (staff
only) no longer moves the order at all. Mocked DB, no network.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.api.routes.auth import get_current_user, get_current_user_optional  # noqa: E402
from main import app  # noqa: E402

CUSTOMER = {"id": "33333333-3333-3333-3333-333333333333", "email": "owner@example.com", "role": "customer"}
STAFF = {"id": "55555555-5555-5555-5555-555555555555", "email": "staff@example.com", "role": "internal"}
QID = "11111111-1111-1111-1111-111111111111"


def quote(**kw):
    base = dict(id=QID, quoteGroupId=QID, status="sent", orderId="o1", projectId=None,
                customerId=None, sentAt=None, calculatedPrice=100.0, quantity=1,
                taxAmount=18.0, shippingPrice=40.0, customer=None, order=None,
                project=None, material=None)
    base.update(kw)
    return SimpleNamespace(**base)



# These tests cover the instant-payment checkout (instant_payment_enabled=true).
# Review-before-payment has its own tests in test_review_before_payment.py.
_instant_mode = None


def setUpModule():
    global _instant_mode
    from unittest.mock import AsyncMock as _AsyncMock, patch as _patch
    _instant_mode = _patch("app.api.routes.customer.review_before_payment", _AsyncMock(return_value=False))
    _instant_mode.start()


def tearDownModule():
    if _instant_mode:
        _instant_mode.stop()

class _Tx:
    def __init__(self):
        self.tx = MagicMock()
        self.tx.quotelineitem.update = AsyncMock()
        # Accepting updates each line only if its status is unchanged (#488).
        self.tx.quotelineitem.update_many = AsyncMock(return_value=1)

    async def __aenter__(self):
        return self.tx

    async def __aexit__(self, *a):
        return False


class ConfirmStatusTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_user_optional, None)

    async def call(self, method, url, **kw):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            return await c.request(method, url, **kw)

    async def test_sending_a_quote_leaves_the_order_status_alone(self):
        app.dependency_overrides[get_current_user] = lambda: STAFF
        draft_line = quote(status="draft")
        db = MagicMock()
        db.quotelineitem.find_unique = AsyncMock(return_value=draft_line)
        db.quotelineitem.find_many = AsyncMock(return_value=[draft_line])
        db.order.find_unique = AsyncMock(return_value=SimpleNamespace(id="o1", status="placed"))
        tx_ctx = _Tx()
        tx_ctx.tx.quotelineitem.update = AsyncMock(return_value=quote())
        tx_ctx.tx.activitylog.create = AsyncMock()
        db.tx = MagicMock(return_value=tx_ctx)
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync:
            r = await self.call("POST", f"/api/quotes/{QID}/send")
        self.assertEqual(r.status_code, 200, r.text)
        sync.assert_awaited_once()
        self.assertIsNone(sync.await_args.kwargs.get("new_status"))

    async def test_customer_accepting_a_quote_on_an_order_marks_it_quote_approved(self):
        app.dependency_overrides[get_current_user] = lambda: CUSTOMER
        db = MagicMock()
        db.quotelineitem.find_many = AsyncMock(return_value=[quote()])
        db.tx = MagicMock(return_value=_Tx())
        db.order.find_unique = AsyncMock(return_value=SimpleNamespace(
            id="o1", orderNumber="ORD-1", status="placed", userId=CUSTOMER["id"], items=[], customer=None))
        with patch("app.api.routes.quotes.db", db), \
             patch("app.api.routes.quotes._assert_quote_owner", AsyncMock()), \
             patch("app.api.routes.quotes._serialize_line_item", side_effect=lambda i, **k: {"id": i.id}), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", AsyncMock()) as sync:
            r = await self.call("PATCH", f"/api/quotes/groups/{QID}/status", json={"status": "accepted"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(sync.await_args.kwargs["new_status"], "quote_approved")

    async def test_customer_confirming_a_model_is_model_confirmed(self):
        app.dependency_overrides[get_current_user_optional] = lambda: None
        result = {"order": SimpleNamespace(items=[]), "orderId": "o1", "orderNumber": "ORD-1",
                  "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0}
        with patch("app.services.orders.create_order_from_quote_lines", AsyncMock(return_value=result)) as create:
            r = await self.call("POST", "/api/customers/confirm-order", json={"items": [{"quoteLineId": QID}]})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["status"], "model_confirmed")
        # The order itself is created with the function's default status.
        self.assertNotIn("initial_status", create.await_args.kwargs)

    def test_new_orders_default_to_model_confirmed(self):
        import inspect
        from app.services.orders import create_order_from_quote_lines
        default = inspect.signature(create_order_from_quote_lines).parameters["initial_status"].default
        self.assertEqual(default, "model_confirmed")


if __name__ == "__main__":
    unittest.main()
