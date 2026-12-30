"""
Targeted regression tests for the customer.py checkout/order-history fixes
made 2026-08-20:

  1. list_orders (GET /api/customers/orders/all) matching a logged-in
     customer's own unlinked guest orders by email, not just userId.
  2. place_order's legacy ("no orderId") checkout flow delegating to
     app/services/orders.py::create_order_from_quote_lines instead of a
     duplicated inline copy -- and inheriting that function's 409-on-race
     handling as a result.
  3. remove_item_from_order recomputing the *Paise integer fields
     alongside the float ones.
  6. optional create-password-at-checkout.
  7. pay-later admin-flag gating.

All DB access is mocked (patching the `db` symbol imported into each
module under test) -- same style as test_routes_integration.py. No live
database or CuraEngine/DFM service involved.
"""

import unittest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient, ASGITransport

from main import app
from app.api.routes.auth import create_access_token
from app.services.money import to_paise


def _customer_mock(email="jane@example.com"):
    return MagicMock(id=str(uuid.uuid4()), name="Jane", email=email, phone="9990001111", company=None)


def _cart_payload():
    return [{"quoteLineId": str(uuid.uuid4()), "quantity": 1}]


def _checkout_body(password=None, payment_method="bank_transfer", email="jane@example.com"):
    body = {
        "customer": {"fullName": "Jane", "email": email, "phone": "9990001111"},
        "delivery": {"method": "pickup"},
        "payment": {"method": payment_method},
        "cart": _cart_payload(),
    }
    if password is not None:
        body["password"] = password
    return body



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

class TestListOrdersGuestLinkage(unittest.IsolatedAsyncioTestCase):
    """Task 1 -- GET /api/customers/orders/all must match a logged-in
    customer's own guest (userId is null) orders by Customer.email, not
    just their own userId."""

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_logged_in_customer_query_includes_email_matched_guest_orders(self):
        user_id = str(uuid.uuid4())
        email = "shopper@example.com"
        token = create_access_token(data={"sub": user_id, "role": "customer"})
        mock_user = MagicMock(id=user_id, name="Shopper", email=email, phone=None, company=None, role="customer")

        captured = {}

        async def fake_find_many(where=None, **kwargs):
            captured["where"] = where
            return []

        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.customer.db") as mock_customer_db:
            mock_auth_db.user.find_unique = AsyncMock(return_value=mock_user)
            mock_customer_db.order.find_many = AsyncMock(side_effect=fake_find_many)
            mock_customer_db.order.count = AsyncMock(return_value=0)
            mock_customer_db.activitylog.find_many = AsyncMock(return_value=[])  # closed drafts (#574)
            # The only account with this address (#683's email-claim rule).
            mock_customer_db.user.find_many = AsyncMock(return_value=[mock_user])

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.get(
                    "/api/customers/orders/all",
                    headers={"Authorization": f"Bearer {token}"},
                )

        self.assertEqual(res.status_code, 200, res.text)
        where = captured["where"]
        self.assertIn("OR", where, "list_orders must scope a logged-in customer with an OR, not userId alone")
        conditions = where["OR"]

        self.assertIn({"userId": user_id}, conditions)

        guest_condition_present = any(
            isinstance(c, dict)
            and c.get("userId") is None
            and c.get("customer", {}).get("is", {}).get("email", {}).get("equals") == email
            and c.get("customer", {}).get("is", {}).get("email", {}).get("mode") == "insensitive"
            for c in conditions
        )
        self.assertTrue(
            guest_condition_present,
            f"Expected an OR condition matching userId=None + Customer.email~={email!r}, got: {conditions!r}",
        )

    async def test_staff_still_sees_everything_unscoped(self):
        """Staff path must stay unchanged -- no OR/email scoping at all."""
        user_id = str(uuid.uuid4())
        token = create_access_token(data={"sub": user_id, "role": "internal"})
        mock_user = MagicMock(id=user_id, name="Staff", email="staff@example.com", phone=None, company=None, role="internal")

        captured = {}

        async def fake_find_many(where=None, **kwargs):
            captured["where"] = where
            return []

        with patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.api.routes.customer.db") as mock_customer_db:
            mock_auth_db.user.find_unique = AsyncMock(return_value=mock_user)
            mock_customer_db.order.find_many = AsyncMock(side_effect=fake_find_many)
            mock_customer_db.order.count = AsyncMock(return_value=0)
            mock_customer_db.activitylog.find_many = AsyncMock(return_value=[])  # closed drafts (#574)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.get(
                    "/api/customers/orders/all",
                    headers={"Authorization": f"Bearer {token}"},
                )

        self.assertEqual(res.status_code, 200, res.text)
        self.assertNotIn("OR", captured["where"] or {})


class TestLegacyCheckoutDelegation(unittest.IsolatedAsyncioTestCase):
    """Task 2 -- the legacy (no orderId) checkout branch must delegate to
    create_order_from_quote_lines instead of its own inline copy, and must
    surface that function's 409-on-race handling."""

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_legacy_checkout_delegates_with_correct_arguments(self):
        mock_customer = _customer_mock()
        fake_order = MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None)

        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create:
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=mock_customer)
            mock_db.project.update = AsyncMock()
            mock_db.user.find_unique = AsyncMock(return_value=None)  # no-password path: account-exists check
            mock_create.return_value = {
                "order": fake_order, "orderId": "order-1", "orderNumber": "FW-TEST",
                "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0,
            }

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/customers/checkout", json=_checkout_body())

        self.assertEqual(res.status_code, 201, res.text)
        mock_create.assert_awaited_once()
        _, kwargs = mock_create.call_args
        self.assertEqual(kwargs.get("customer_id"), mock_customer.id)
        self.assertEqual(kwargs.get("delivery_method"), "pickup")
        self.assertEqual(kwargs.get("payment_method"), "bank_transfer")
        self.assertFalse(kwargs.get("reuse_confirmed_order_for_project"))

    async def test_legacy_checkout_propagates_409_on_concurrent_quote_consumption(self):
        """This is the exact scenario 5246a515 fixed for confirm_order/
        quotes.py -- two callers racing to consume the same QuoteLineItem.
        Before this fix, place_order's legacy flow had its own copy of the
        check-then-create logic with no unique-constraint handling, so this
        would have surfaced as a raw 500. It must now come back as the
        shared function's clean 409."""
        mock_customer = _customer_mock()

        from fastapi import HTTPException, status as http_status

        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create:
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=mock_customer)
            mock_create.side_effect = HTTPException(
                http_status.HTTP_409_CONFLICT,
                "One or more of these quotes were already accepted by a concurrent request.",
            )

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/customers/checkout", json=_checkout_body())

        self.assertEqual(res.status_code, 409, res.text)

    async def test_legacy_checkout_rejects_empty_cart(self):
        mock_customer = _customer_mock()
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=mock_customer)
            body = _checkout_body()
            body["cart"] = []
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/customers/checkout", json=body)
        self.assertEqual(res.status_code, 400)


class TestRemoveItemPaiseRecompute(unittest.IsolatedAsyncioTestCase):
    """Task 3 -- DELETE /api/customers/orders/{id}/items/{item_id} must
    recompute subtotalPaise/taxAmountPaise/totalAmountPaise, not just the
    float fields."""

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_remove_item_recomputes_paise_fields(self):
        order_id = str(uuid.uuid4())
        item_id = str(uuid.uuid4())
        remaining_item = MagicMock(
            totalPrice=100.0,
            quantity=1,
            filamentGrams=None,
            quoteLine=None,
            reviewReason=None,
        )
        # Parts come off only at checkout (2026-10-26 audit).
        order_mock = MagicMock(id=order_id, userId=None, deliveryMethod="standard", deliveryCost=50.0,
                               items=[MagicMock(id=item_id), MagicMock(id=str(uuid.uuid4()))],
                               status="model_confirmed")

        captured = {}

        async def fake_update(where=None, data=None, **kwargs):
            captured["data"] = data
            return MagicMock()

        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=order_mock)
            # The delete and the new totals go through the transaction that
            # holds the order lock (#402); a separate mock, so a write made
            # outside it would fail this test.
            tx = MagicMock()
            tx.query_raw = AsyncMock(return_value=[])
            tx.order.find_unique = AsyncMock(return_value=order_mock)  # status re-read under the lock
            tx.orderitem.count = AsyncMock(return_value=2)
            tx.orderitem.delete = AsyncMock()
            tx.orderitem.find_many = AsyncMock(return_value=[remaining_item])
            tx.order.update = AsyncMock(side_effect=fake_update)
            mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=tx)
            mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
            mock_db.orderitem.delete = AsyncMock()
            mock_db.order.update = AsyncMock()

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.delete(f"/api/customers/orders/{order_id}/items/{item_id}")

        self.assertEqual(res.status_code, 200, res.text)
        # Both writes went through the locked transaction, none outside it.
        tx.orderitem.delete.assert_awaited_once()
        tx.order.update.assert_awaited_once()
        mock_db.orderitem.delete.assert_not_awaited()
        mock_db.order.update.assert_not_awaited()
        data = captured["data"]
        # subtotal = 100.0, tax = 18.0, recalculated delivery = 40.0 (SHIPPING_MINIMUM) -> total = 158.0
        self.assertEqual(data["subtotal"], 100.0)
        self.assertEqual(data["taxAmount"], 18.0)
        self.assertEqual(data["deliveryCost"], 40.0)
        self.assertEqual(data["deliveryCostPaise"], 4000)
        self.assertEqual(data["totalAmount"], 158.0)
        self.assertEqual(data["subtotalPaise"], to_paise(100.0))
        self.assertEqual(data["taxAmountPaise"], to_paise(18.0))
        self.assertEqual(data["totalAmountPaise"], to_paise(158.0))
        self.assertEqual(data["totalAmountPaise"], 15800)

    async def test_the_last_part_cannot_be_removed(self):
        """#402: removing the only part left an empty Rs 0 order behind."""
        order_id = str(uuid.uuid4())
        item_id = str(uuid.uuid4())
        order_mock = MagicMock(id=order_id, userId=None, orderNumber="FW-1", items=[MagicMock(id=item_id)],
                               status="model_confirmed")
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=order_mock)
            mock_db.orderitem.delete = AsyncMock()
            mock_db.order.update = AsyncMock()
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.delete(f"/api/customers/orders/{order_id}/items/{item_id}")
        self.assertEqual(res.status_code, 409, res.text)
        self.assertIn("only part", res.json()["detail"])
        mock_db.orderitem.delete.assert_not_awaited()
        mock_db.order.update.assert_not_awaited()

    async def test_an_order_placed_meanwhile_keeps_its_parts(self):
        """#576 review: the status was checked only before the lock. If
        checkout placed the order in between, a part was still removed."""
        order_id = str(uuid.uuid4())
        item_id = str(uuid.uuid4())
        draft = MagicMock(id=order_id, userId=None, orderNumber="FW-1", status="model_confirmed",
                          items=[MagicMock(id=item_id), MagicMock(id=str(uuid.uuid4()))])
        tx = MagicMock()
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(return_value=MagicMock(id=order_id, status="placed"))
        tx.orderitem.count = AsyncMock(return_value=2)
        tx.orderitem.delete = AsyncMock()
        tx.order.update = AsyncMock()
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=draft)  # read before the checkout committed
            mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=tx)
            mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.delete(f"/api/customers/orders/{order_id}/items/{item_id}")
        self.assertEqual(res.status_code, 409, res.text)
        self.assertIn("has been placed", res.json()["detail"])
        tx.orderitem.delete.assert_not_awaited()
        tx.order.update.assert_not_awaited()

    async def test_two_removals_at_once_cannot_empty_the_order(self):
        """#402 review: both requests read 2 parts before either deleted. The
        count is taken again under the order lock, so the second is refused."""
        order_id = str(uuid.uuid4())
        item_id = str(uuid.uuid4())
        order_mock = MagicMock(id=order_id, userId=None, orderNumber="FW-1", status="model_confirmed",
                               items=[MagicMock(id=item_id), MagicMock(id=str(uuid.uuid4()))])
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=order_mock)  # read before the other removal committed
            mock_db.orderitem.delete = AsyncMock()
            mock_db.order.update = AsyncMock()
            mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=mock_db)
            mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
            mock_db.query_raw = AsyncMock(return_value=[])
            mock_db.orderitem.count = AsyncMock(return_value=1)  # under the lock: the other one is gone
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.delete(f"/api/customers/orders/{order_id}/items/{item_id}")
        self.assertEqual(res.status_code, 409, res.text)
        self.assertIn("FOR UPDATE", mock_db.query_raw.await_args.args[0])
        mock_db.orderitem.delete.assert_not_awaited()
        mock_db.order.update.assert_not_awaited()


class TestCheckoutCreatePassword(unittest.IsolatedAsyncioTestCase):
    """Task 6 -- optional create-password-at-checkout."""

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    def _mock_common(self, mock_db, mock_create):
        mock_customer = _customer_mock()
        mock_db.customer.find_unique = AsyncMock(return_value=None)
        mock_db.customer.create = AsyncMock(return_value=mock_customer)
        mock_db.project.update = AsyncMock()
        fake_order = MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None)
        mock_create.return_value = {
            "order": fake_order, "orderId": "order-1", "orderNumber": "FW-TEST",
            "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0,
        }
        return mock_customer, fake_order

    async def test_password_provided_creates_account_and_returns_token(self):
        new_user = MagicMock(id="new-user-id", name="Test Customer", email="test@example.com", company=None)
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create, \
             patch("app.api.routes.auth.create_user_account", new_callable=AsyncMock) as mock_create_account:
            mock_customer, fake_order = self._mock_common(mock_db, mock_create)
            mock_db.user.find_many = AsyncMock(return_value=[])  # no existing account
            mock_db.order.update = AsyncMock(return_value=MagicMock(id=fake_order.id, orderNumber="FW-TEST"))
            mock_create_account.return_value = (new_user, "fresh.jwt.token")

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/customers/checkout",
                    json=_checkout_body(password="a-strong-password"),
                )

        self.assertEqual(res.status_code, 201, res.text)
        data = res.json()
        self.assertTrue(data["accountCreated"])
        self.assertFalse(data["accountExists"])
        # snake_case, matching auth.py's register()/login() response shape --
        # not "accessToken" -- see the comment at the response construction
        # site for why (useCustomerAuthStore.setCredentials expects this).
        self.assertEqual(data["access_token"], "fresh.jwt.token")
        self.assertEqual(data["user"]["id"], "new-user-id")
        self.assertEqual(data["user"]["email"], "test@example.com")
        mock_create_account.assert_awaited_once()
        # userId must be linked directly, not via the email-match lookup
        # list_orders (Task 1) relies on for orders that were never linked
        # at creation.
        mock_db.order.update.assert_awaited_once_with(
            where={"id": fake_order.id},
            data={"user": {"connect": {"id": new_user.id}}},
            include={"customer": True, "items": True},
        )

    async def test_an_account_made_at_checkout_is_a_recorded_sign_in(self):
        # Metorite 1574: the response carries a session, so it is a sign-in.
        new_user = MagicMock(id="new-user-id", name="Test Customer", email="test@example.com", company=None,
                             role="customer")
        auth_db = MagicMock()
        auth_db.activitylog.create = AsyncMock()
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.auth.db", auth_db), \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create, \
             patch("app.api.routes.auth.create_user_account", new_callable=AsyncMock) as mock_create_account:
            _, fake_order = self._mock_common(mock_db, mock_create)
            mock_db.user.find_many = AsyncMock(return_value=[])  # no existing account
            mock_db.order.update = AsyncMock(return_value=MagicMock(id=fake_order.id, orderNumber="FW-TEST"))
            mock_create_account.return_value = (new_user, "fresh.jwt.token")
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/customers/checkout", json=_checkout_body(password="a-strong-password"))

        self.assertEqual(res.status_code, 201, res.text)
        rows = [c.kwargs["data"] for c in auth_db.activitylog.create.await_args_list]
        self.assertEqual([r["action"] for r in rows], ["login_succeeded"])
        self.assertEqual(rows[0]["userId"], "new-user-id")
        details = rows[0]["details"].data
        self.assertEqual((details["method"], details["role"], details["twoFactor"]), ("checkout", "customer", False))
        self.assertNotIn("a-strong-password", repr(details))
        self.assertNotIn("fresh.jwt.token", repr(details))

    async def test_a_password_bcrypt_cannot_take_is_refused_before_anything_is_placed(self):
        # Review of Metorite 1574: over 72 bytes, bcrypt raised (a 500).
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create:
            self._mock_common(mock_db, mock_create)
            mock_db.user.find_unique = AsyncMock(return_value=None)
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/customers/checkout", json=_checkout_body(password="é" * 37))
        self.assertEqual(res.status_code, 400, res.text)
        self.assertIn("at most 72 characters", res.json()["detail"])
        mock_create.assert_not_awaited()
        mock_db.customer.create.assert_not_awaited()

    async def test_password_provided_but_account_already_exists(self):
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create, \
             patch("app.api.routes.auth.create_user_account", new_callable=AsyncMock) as mock_create_account:
            self._mock_common(mock_db, mock_create)
            mock_db.user.find_many = AsyncMock(return_value=[MagicMock(id="existing-user-id", email="jane@example.com")])
            mock_db.order.update = AsyncMock()

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/customers/checkout",
                    json=_checkout_body(password="a-strong-password"),
                )

        self.assertEqual(res.status_code, 201, res.text)
        data = res.json()
        self.assertFalse(data["accountCreated"])
        self.assertTrue(data["accountExists"])
        self.assertIsNone(data["access_token"])
        self.assertIsNone(data["user"])
        mock_create_account.assert_not_awaited()
        mock_db.order.update.assert_not_awaited()

    async def test_password_omitted_is_byte_identical_to_plain_guest_checkout(self):
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create, \
             patch("app.api.routes.auth.create_user_account", new_callable=AsyncMock) as mock_create_account:
            self._mock_common(mock_db, mock_create)
            mock_db.user.find_many = AsyncMock()
            mock_db.order.update = AsyncMock()

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/customers/checkout", json=_checkout_body(password=None))

        self.assertEqual(res.status_code, 201, res.text)
        data = res.json()
        self.assertFalse(data["accountCreated"])
        self.assertFalse(data["accountExists"])
        self.assertIsNone(data["access_token"])
        self.assertIsNone(data["user"])
        mock_db.user.find_many.assert_not_awaited()
        mock_create_account.assert_not_awaited()
        mock_db.order.update.assert_not_awaited()


class TestCheckoutPayLaterGate(unittest.IsolatedAsyncioTestCase):
    """Task 7 -- admin-configurable pay-later gate."""

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_bank_transfer_rejected_when_flag_disabled(self):
        mock_customer = _customer_mock()
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.config.get_config", new_callable=AsyncMock) as mock_get_config:
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=mock_customer)
            mock_get_config.return_value = {"settings": {"PAY_LATER_ENABLED": 0.0}}

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/customers/checkout",
                    json=_checkout_body(payment_method="bank_transfer"),
                )

        self.assertEqual(res.status_code, 400, res.text)
        self.assertIn("unavailable", res.json()["detail"].lower())

    async def test_pay_later_defaults_to_enabled_when_setting_unset(self):
        mock_customer = _customer_mock()
        fake_order = MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None)
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.config.get_config", new_callable=AsyncMock) as mock_get_config, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create:
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=mock_customer)
            mock_db.project.update = AsyncMock()
            mock_db.user.find_unique = AsyncMock(return_value=None)
            mock_get_config.return_value = {"settings": {}}  # key never seeded -> code default
            mock_create.return_value = {
                "order": fake_order, "orderId": "order-1", "orderNumber": "FW-TEST",
                "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0,
            }

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/customers/checkout",
                    json=_checkout_body(payment_method="bank_transfer"),
                )

        self.assertEqual(res.status_code, 201, res.text)

    async def test_card_payment_unaffected_by_pay_later_flag(self):
        """Gateway methods (card/upi) must never even consult the flag."""
        mock_customer = _customer_mock()
        fake_order = MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None)
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.config.get_config", new_callable=AsyncMock) as mock_get_config, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create:
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=mock_customer)
            mock_db.project.update = AsyncMock()
            mock_db.user.find_unique = AsyncMock(return_value=None)
            mock_create.return_value = {
                "order": fake_order, "orderId": "order-1", "orderNumber": "FW-TEST",
                "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0,
            }

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/customers/checkout",
                    json=_checkout_body(payment_method="card"),
                )

        self.assertEqual(res.status_code, 201, res.text)
        mock_get_config.assert_not_awaited()


class TestCheckoutRefusesPayLater(unittest.IsolatedAsyncioTestCase):
    """#479, owner decision 2026-12-14: Pay Later is credit, a staff decision
    per order. Checkout has no payment picker, so only a direct API call can
    ask for it: refused for guests and customers, before anything is written."""

    async def _post(self, user=None, *, review=False, method="pay_later"):
        from app.api.routes.auth import get_current_user_optional
        app.dependency_overrides[get_current_user_optional] = lambda: user
        self.addCleanup(app.dependency_overrides.pop, get_current_user_optional, None)
        fake_order = MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None)
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=review)), \
             patch("app.services.config.get_config", new_callable=AsyncMock, return_value={"settings": {}}), \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create:
            mock_db.customer.find_first = AsyncMock(return_value=None)
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=_customer_mock())
            mock_db.customer.update = AsyncMock(return_value=_customer_mock())
            mock_db.project.update = AsyncMock()
            mock_db.user.find_unique = AsyncMock(return_value=None)
            mock_create.return_value = {
                "order": fake_order, "orderId": "order-1", "orderNumber": "FW-TEST",
                "subtotal": 100.0, "taxAmount": 18.0, "totalAmount": 118.0,
            }
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/customers/checkout", json=_checkout_body(payment_method=method))
        return res, mock_db, mock_create

    async def test_a_guest_or_customer_cannot_choose_pay_later(self):
        for user in (None, {"id": "u1", "role": "customer", "email": "jane@example.com"}):
            res, mock_db, mock_create = await self._post(user)
            self.assertEqual(res.status_code, 400, res.text)
            self.assertIn("Pay Later isn't available at checkout", res.json()["detail"])
            # Nothing written (#571).
            mock_db.customer.create.assert_not_called()
            mock_db.customer.update.assert_not_called()
            mock_create.assert_not_awaited()

    async def test_bank_transfer_still_goes_through(self):
        res, _, mock_create = await self._post({"id": "u1", "role": "customer", "email": "jane@example.com"},
                                               method="bank_transfer")
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(mock_create.await_args.kwargs["payment_method"], "bank_transfer")

    async def test_staff_may_still_place_a_pay_later_order(self):
        res, _, mock_create = await self._post({"id": "s1", "role": "internal", "email": "staff@fracktal.in"})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(mock_create.await_args.kwargs["payment_method"], "pay_later")

    async def test_a_review_submission_is_not_refused_by_this_rule(self):
        # The server itself stores review submissions as pay_later.
        res, _, mock_create = await self._post({"id": "u1", "role": "customer", "email": "jane@example.com"}, review=True)
        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(mock_create.await_args.kwargs["payment_method"], "pay_later")

    async def _post_draft(self, review_draft):
        """Checkout of an existing draft: it keeps the mode it was made in."""
        from types import SimpleNamespace
        item = SimpleNamespace(quantity=1, quoteLine=SimpleNamespace(filamentGrams=100.0, expiresAt=None))
        # A draft (#591: checkout only takes model_confirmed), updated under its row lock.
        existing = SimpleNamespace(id="order-1", userId=None, subtotal=100.0, items=[item],
                                   reviewBeforePayment=review_draft, projectId=None,
                                   status="model_confirmed", orderNumber="FW-TEST")
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.customer.review_before_payment", AsyncMock(return_value=not review_draft)), \
             patch("app.services.config.get_config", new_callable=AsyncMock, return_value={"settings": {}}):
            mock_db.order.find_unique = AsyncMock(return_value=existing)
            mock_db.tx = _tx_to(mock_db)
            mock_db.customer.find_first = AsyncMock(return_value=None)
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=_customer_mock())
            mock_db.order.update = AsyncMock(return_value=MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None))
            body = _checkout_body(payment_method="pay_later")
            body.update({"orderId": "order-1", "cart": []})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/customers/checkout", json=body)
        return res, mock_db

    async def test_a_non_review_draft_is_refused_whatever_the_current_setting(self):
        res, mock_db = await self._post_draft(review_draft=False)  # current setting: review
        self.assertEqual(res.status_code, 400, res.text)
        self.assertIn("Pay Later isn't available", res.json()["detail"])
        mock_db.customer.create.assert_not_called()
        mock_db.order.update.assert_not_called()

    async def test_a_review_draft_still_submits_after_instant_payment_is_on(self):
        res, mock_db = await self._post_draft(review_draft=True)  # current setting: instant
        self.assertNotIn("Pay Later isn't available", res.text)
        self.assertEqual(res.status_code, 201, res.text)
        mock_db.order.update.assert_awaited()


class TestCustomerConfirmOrderAndCheckoutDfmGate(unittest.IsolatedAsyncioTestCase):
    """
    Route-level tests for POST /api/customers/confirm-order and POST /api/customers/checkout
    exercising the DFM gate with null-score (manual) quotes and failed DFM quotes.
    """

    async def asyncSetUp(self):
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"

    async def test_confirm_order_with_null_dfm_score_manual_quote_succeeds(self):
        """
        A manual quote created without DFM (dfmScore=None, dfmVerdict=None)
        must proceed through confirm-order without requiring an override or raising an error.
        """
        quote_id = str(uuid.uuid4())
        quote_mock = MagicMock(
            id=quote_id,
            dfmScore=None,
            dfmVerdict=None,
            dfmAnalysisJson=None,
            quantity=1,
            calculatedPrice=100.0,
            calculatedPricePaise=10000,
            expiresAt=None,
            internalNotes=None,
            geometryHash=None,
            configJson={},
            color=None,
            folderPath=None,
            material=None,
            process=None,
        )
        fake_order = MagicMock(
            id="order-confirm-1",
            orderNumber="FW-CONFIRM-1",
            status="confirmed",
            subtotal=100.0,
            taxAmount=18.0,
            totalAmount=118.0,
        )

        with patch("app.services.orders.db") as mock_orders_db, \
             patch("app.services.config.get_config", new=AsyncMock(return_value={"settings": {"DFM_MIN_SCORE": 30.0}})):
            mock_orders_db.quotelineitem.find_unique = AsyncMock(return_value=quote_mock)
            mock_orders_db.uploadedfile.find_unique = AsyncMock(return_value=None)
            mock_orders_db.quotelineitem.find_first = AsyncMock(return_value=None)
            mock_orders_db.orderitem.find_first = AsyncMock(return_value=None)
            mock_orders_db.order.find_first = AsyncMock(return_value=None)
            mock_orders_db.order.create = AsyncMock(return_value=fake_order)
            mock_orders_db.order.update = AsyncMock(return_value=fake_order)
            mock_orders_db.orderitem.create = AsyncMock()
            mock_orders_db.quotelineitem.update = AsyncMock()
            mock_orders_db.precisionoption.find_unique = AsyncMock(return_value=None)
            mock_orders_db.uploadedfile.find_first = AsyncMock(return_value=None)
            mock_orders_db.project.update = AsyncMock()

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/customers/confirm-order",
                    json={"items": [{"quoteLineId": quote_id}]},
                )

        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(res.json()["message"], "Order confirmed")

    async def test_confirm_order_with_failed_dfm_quote_blocks_without_override(self):
        """
        A quote where DFM analysis failed or timed out (dfmScore=None, dfmVerdict='consult')
        must be blocked during confirm-order unless overridden by staff.
        """
        quote_id = str(uuid.uuid4())
        quote_failed = MagicMock(
            id=quote_id,
            dfmScore=None,
            dfmVerdict="consult",
            dfmAnalysisJson={"status": "failed", "error": "timeout"},
            quantity=1,
            calculatedPrice=100.0,
            calculatedPricePaise=10000,
            expiresAt=None,
            internalNotes=None,
            geometryHash=None,
            configJson={},
            color=None,
            folderPath=None,
            material=None,
            process=None,
        )

        with patch("app.services.orders.db") as mock_orders_db, \
             patch("app.services.config.get_config", new=AsyncMock(return_value={"settings": {"DFM_MIN_SCORE": 30.0}})):
            mock_orders_db.quotelineitem.find_unique = AsyncMock(return_value=quote_failed)
            mock_orders_db.uploadedfile.find_unique = AsyncMock(return_value=None)
            mock_orders_db.quotelineitem.find_first = AsyncMock(return_value=None)
            mock_orders_db.orderitem.find_first = AsyncMock(return_value=None)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/customers/confirm-order",
                    json={"items": [{"quoteLineId": quote_id}]},
                )

        self.assertEqual(res.status_code, 400, res.text)
        self.assertIn("requires manual review", res.json()["detail"])

    async def test_confirm_order_with_failed_dfm_quote_allows_staff_override(self):
        """
        A quote where DFM failed can be confirmed by staff if an explicit overrideReason is provided.
        """
        quote_id = str(uuid.uuid4())
        quote_failed = MagicMock(
            id=quote_id,
            dfmScore=None,
            dfmVerdict="consult",
            dfmAnalysisJson={"status": "failed"},
            quantity=1,
            calculatedPrice=100.0,
            calculatedPricePaise=10000,
            expiresAt=None,
            internalNotes=None,
            geometryHash=None,
            configJson={},
            color=None,
            folderPath=None,
            material=None,
            process=None,
        )
        fake_order = MagicMock(
            id="order-confirm-2",
            orderNumber="FW-CONFIRM-2",
            status="confirmed",
            subtotal=100.0,
            taxAmount=18.0,
            totalAmount=118.0,
        )
        staff_token = create_access_token(data={"sub": "staff-user-id", "role": "internal"})

        with patch("app.services.orders.db") as mock_orders_db, \
             patch("app.api.routes.auth.db") as mock_auth_db, \
             patch("app.services.config.get_config", new=AsyncMock(return_value={"settings": {"DFM_MIN_SCORE": 30.0}})):
            mock_auth_db.user.find_unique = AsyncMock(return_value=MagicMock(id="staff-user-id", role="internal"))
            mock_orders_db.quotelineitem.find_unique = AsyncMock(return_value=quote_failed)
            mock_orders_db.uploadedfile.find_unique = AsyncMock(return_value=None)
            mock_orders_db.quotelineitem.find_first = AsyncMock(return_value=None)
            mock_orders_db.orderitem.find_first = AsyncMock(return_value=None)
            mock_orders_db.order.find_first = AsyncMock(return_value=None)
            mock_orders_db.order.create = AsyncMock(return_value=fake_order)
            mock_orders_db.order.update = AsyncMock(return_value=fake_order)
            mock_orders_db.orderitem.create = AsyncMock()
            mock_orders_db.quotelineitem.update = AsyncMock()
            mock_orders_db.precisionoption.find_unique = AsyncMock(return_value=None)
            mock_orders_db.uploadedfile.find_first = AsyncMock(return_value=None)
            mock_orders_db.project.update = AsyncMock()

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post(
                    "/api/customers/confirm-order",
                    headers={"Authorization": f"Bearer {staff_token}"},
                    json={
                        "items": [{
                            "quoteLineId": quote_id,
                            "ignoreDfm": True,
                            "overrideReason": "Manual approval by engineering team"
                        }]
                    },
                )

        self.assertEqual(res.status_code, 201, res.text)
        mock_orders_db.quotelineitem.update.assert_any_await(
            where={"id": quote_id},
            data={"internalNotes": "DFM Bypass (Service Unavailable): Manual approval by engineering team"}
        )


if __name__ == "__main__":
    unittest.main()



def _tx_to(db):
    """db.tx() that runs on the same mock, so checkout's locked draft update
    (#574) still lands on db.order.update."""
    class _Tx:
        async def __aenter__(self):
            return db
        async def __aexit__(self, *a):
            return False
    db.query_raw = AsyncMock()
    return MagicMock(return_value=_Tx())


class TestCheckoutExistingOrderPaise(unittest.IsolatedAsyncioTestCase):
    """2026-10-15 prod DB audit: checking out an existing order updated the
    rupee totals but not the paise ones, and payments charge totalAmountPaise
    first -- a courier order would have been charged without its delivery."""

    async def test_courier_checkout_writes_every_paise_total(self):
        from types import SimpleNamespace
        item = SimpleNamespace(quantity=1, quoteLine=SimpleNamespace(filamentGrams=500.0))
        existing = SimpleNamespace(id="order-1", userId=None, subtotal=100.0, items=[item],
                                   reviewBeforePayment=False, projectId=None,
                                   status="model_confirmed", orderNumber="FW-TEST")
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=existing)
            mock_db.tx = _tx_to(mock_db)
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=_customer_mock())
            mock_db.order.update = AsyncMock(return_value=MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None))
            body = _checkout_body(payment_method="card")
            body.update({"orderId": "order-1", "cart": [],
                         "delivery": {"method": "courier", "address": {"line1": "1 St", "city": "Bengaluru",
                                                                       "state": "KA", "postalCode": "560001", "country": "India"}}})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/customers/checkout", json=body)

        self.assertEqual(res.status_code, 201, res.text)
        data = mock_db.order.update.await_args_list[0].kwargs["data"]
        self.assertGreater(data["deliveryCost"], 0)
        self.assertEqual(data["totalAmountPaise"], round(data["totalAmount"] * 100))
        self.assertEqual(data["deliveryCostPaise"], round(data["deliveryCost"] * 100))
        self.assertEqual(data["subtotalPaise"], 10000)
        self.assertEqual(data["taxAmountPaise"], 1800)


class TestCheckoutNotes(unittest.IsolatedAsyncioTestCase):
    """2026-10-16 DB review: checkout wrote the customer's notes into
    orders.trackingNumber; they belong in orders.notes."""

    async def test_existing_order_notes_go_to_notes(self):
        from types import SimpleNamespace
        existing = SimpleNamespace(id="order-1", userId=None, subtotal=100.0, items=[SimpleNamespace(quantity=1, quoteLine=None)],
                                   reviewBeforePayment=False, projectId=None,
                                   status="model_confirmed", orderNumber="FW-TEST")
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=existing)
            mock_db.tx = _tx_to(mock_db)
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=_customer_mock())
            mock_db.order.update = AsyncMock(return_value=MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None))
            body = _checkout_body()
            body.update({"orderId": "order-1", "cart": [], "notes": "Please deliver after 5 pm"})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/customers/checkout", json=body)
        self.assertEqual(res.status_code, 201, res.text)
        data = mock_db.order.update.await_args_list[0].kwargs["data"]
        self.assertEqual(data["notes"], "Please deliver after 5 pm")
        self.assertNotIn("trackingNumber", data)

    async def test_legacy_checkout_passes_notes_not_a_tracking_number(self):
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as mock_create:
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=_customer_mock())
            mock_db.quotelineitem.find_many = AsyncMock(return_value=[])
            mock_create.return_value = {"order": MagicMock(id="o", orderNumber="FW-1", projectId=None), "orderId": "o",
                                        "orderNumber": "FW-1", "subtotal": 1.0, "taxAmount": 0.18, "totalAmount": 1.18}
            body = _checkout_body()
            body["notes"] = "Gift wrap"
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/customers/checkout", json=body)
        self.assertEqual(res.status_code, 201, res.text)
        kwargs = mock_create.await_args.kwargs
        self.assertEqual(kwargs.get("notes"), "Gift wrap")
        self.assertIsNone(kwargs.get("tracking_number"))


class TestCheckoutShippingEstimate(unittest.IsolatedAsyncioTestCase):
    async def test_cart_courier_estimate_light_and_heavy_and_pickup_free(self):
        from types import SimpleNamespace

        light_ql = SimpleNamespace(id="ql-light", filamentGrams=50.0)
        heavy_ql = SimpleNamespace(id="ql-heavy", filamentGrams=1000.0)

        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.quotelineitem.find_many = AsyncMock(return_value=[light_ql])
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                light_res = await client.post(
                    "/api/customers/checkout/shipping-estimate",
                    json={"deliveryMethod": "courier", "cart": [{"quoteLineId": "ql-light", "quantity": 1}]},
                )
                pickup_res = await client.post(
                    "/api/customers/checkout/shipping-estimate",
                    json={"deliveryMethod": "pickup", "cart": [{"quoteLineId": "ql-light", "quantity": 1}]},
                )

            self.assertEqual(light_res.status_code, 200, light_res.text)
            self.assertEqual(light_res.json()["deliveryCost"], 40.0)
            self.assertEqual(light_res.json()["deliveryCostPaise"], 4000)

            self.assertEqual(pickup_res.status_code, 200, pickup_res.text)
            self.assertEqual(pickup_res.json()["deliveryCost"], 0.0)
            self.assertEqual(pickup_res.json()["deliveryCostPaise"], 0)

            mock_db.quotelineitem.find_many = AsyncMock(return_value=[heavy_ql])
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                heavy_res = await client.post(
                    "/api/customers/checkout/shipping-estimate",
                    json={"deliveryMethod": "courier", "cart": [{"quoteLineId": "ql-heavy", "quantity": 2}]},
                )
            self.assertEqual(heavy_res.status_code, 200, heavy_res.text)
            # 2000g * 1.20 = 2.4 kg * 80 = 192.0
            self.assertEqual(heavy_res.json()["deliveryCost"], 192.0)
            self.assertEqual(heavy_res.json()["deliveryCostPaise"], 19200)

    async def test_existing_order_estimate_matches_saved_order_and_blocks_stale_submit(self):
        from types import SimpleNamespace

        existing = SimpleNamespace(
            id="ord-ship-1",
            userId=None,
            subtotal=500.0,
            items=[SimpleNamespace(quantity=1, quoteLine=SimpleNamespace(filamentGrams=100.0))],
            reviewBeforePayment=False,
            projectId=None,
            status="model_confirmed",
            orderNumber="FW-SHIP",
        )
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=existing)
            mock_db.tx = _tx_to(mock_db)
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=_customer_mock())
            mock_db.order.update = AsyncMock(return_value=MagicMock(id="ord-ship-1", orderNumber="FW-SHIP", projectId=None))

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                est_res = await client.post(
                    "/api/customers/checkout/shipping-estimate",
                    json={"orderId": "ord-ship-1", "deliveryMethod": "courier", "cart": []},
                )
                self.assertEqual(est_res.status_code, 200, est_res.text)
                self.assertEqual(est_res.json()["deliveryCost"], 40.0)
                self.assertEqual(est_res.json()["deliveryCostPaise"], 4000)

                # Simulate underlying weight changing before checkout submit
                existing.items[0].quoteLine.filamentGrams = 2000.0
                body = _checkout_body()
                body.update({
                    "orderId": "ord-ship-1",
                    "cart": [],
                    "delivery": {
                        "method": "courier",
                        "address": {"line1": "12 MG Rd", "city": "Bengaluru", "state": "KA", "postalCode": "560001"},
                    },
                    "expectedDeliveryCostPaise": 4000,
                })
                stale_res = await client.post("/api/customers/checkout", json=body)
                self.assertEqual(stale_res.status_code, 409, stale_res.text)
                self.assertIn("192.00", stale_res.json()["detail"])

                # Confirming with the updated shipping cost succeeds
                body["expectedDeliveryCostPaise"] = 19200
                ok_res = await client.post("/api/customers/checkout", json=body)
                self.assertEqual(ok_res.status_code, 201, ok_res.text)
                saved_data = mock_db.order.update.await_args_list[0].kwargs["data"]
                self.assertEqual(saved_data["deliveryCost"], 192.0)
                self.assertEqual(saved_data["deliveryCostPaise"], 19200)


class TestCheckoutFollowups571(unittest.IsolatedAsyncioTestCase):
    """#571, from the #561 review: a stale-shipping 409 writes nothing, only
    staff may act on someone else's order (a legacy 'user' role is not staff),
    and a multi-part cart's shipping uses every part's weight x quantity."""

    def tearDown(self):
        app.dependency_overrides.clear()

    def _as(self, user):
        from app.api.routes.auth import get_current_user_optional
        app.dependency_overrides[get_current_user_optional] = lambda: user

    def _owned_order(self, grams=100.0):
        from types import SimpleNamespace
        return SimpleNamespace(
            id="ord-owned", userId="owner-1", subtotal=500.0,
            items=[SimpleNamespace(quantity=1, quoteLine=SimpleNamespace(filamentGrams=grams))],
            reviewBeforePayment=False, projectId=None, status="model_confirmed", orderNumber="FW-OWNED",
        )

    async def test_a_stale_shipping_409_writes_nothing(self):
        existing = self._owned_order(grams=2000.0)  # now Rs 192, not the Rs 40 the page showed
        self._as({"id": "owner-1", "role": "customer", "email": "jane@example.com"})
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=existing)
            mock_db.tx = _tx_to(mock_db)
            mock_db.customer.find_first = AsyncMock(return_value=_customer_mock())
            mock_db.customer.find_unique = AsyncMock(return_value=_customer_mock())
            mock_db.customer.create = AsyncMock(return_value=_customer_mock())
            mock_db.customer.update = AsyncMock(return_value=_customer_mock())
            mock_db.order.update = AsyncMock()
            body = _checkout_body()
            body.update({
                "orderId": "ord-owned", "cart": [], "expectedDeliveryCostPaise": 4000,
                "delivery": {"method": "courier", "address": {"line1": "1 St", "city": "Bengaluru",
                                                              "state": "KA", "postalCode": "560001"}},
            })
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/customers/checkout", json=body)

        self.assertEqual(res.status_code, 409, res.text)
        mock_db.customer.create.assert_not_awaited()
        mock_db.customer.update.assert_not_awaited()
        mock_db.order.update.assert_not_awaited()

    async def test_only_staff_may_estimate_or_check_out_someone_elses_order(self):
        cases = [
            (None, 401, 401),
            ({"id": "other", "role": "customer", "email": "o@example.com"}, 403, 403),
            ({"id": "other", "role": "user", "email": "o@example.com"}, 403, 403),  # legacy role: not staff
            ({"id": "owner-1", "role": "customer", "email": "jane@example.com"}, 200, None),
            ({"id": "staff-1", "role": "internal", "email": "s@example.com"}, 200, None),
        ]
        for user, estimate_status, checkout_status in cases:
            with self.subTest(user=user and user["role"], id=user and user["id"]):
                app.dependency_overrides.clear()
                if user is not None:
                    self._as(user)
                with patch("app.api.routes.customer.db") as mock_db:
                    mock_db.order.find_unique = AsyncMock(return_value=self._owned_order())
                    mock_db.tx = _tx_to(mock_db)
                    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                        est = await client.post(
                            "/api/customers/checkout/shipping-estimate",
                            json={"orderId": "ord-owned", "deliveryMethod": "courier", "cart": []},
                        )
                        self.assertEqual(est.status_code, estimate_status, est.text)
                        if checkout_status is not None:
                            body = _checkout_body(email=(user or {}).get("email", "jane@example.com"))
                            body.update({"orderId": "ord-owned", "cart": []})
                            out = await client.post("/api/customers/checkout", json=body)
                            self.assertEqual(out.status_code, checkout_status, out.text)

    async def test_a_multi_part_cart_counts_every_part_and_quantity(self):
        from types import SimpleNamespace
        from app.services.money import compute_shipping_price
        lines = [SimpleNamespace(id="ql-a", filamentGrams=300.0), SimpleNamespace(id="ql-b", filamentGrams=200.0)]
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.quotelineitem.find_many = AsyncMock(return_value=lines)
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post(
                    "/api/customers/checkout/shipping-estimate",
                    json={"deliveryMethod": "courier",
                          "cart": [{"quoteLineId": "ql-a", "quantity": 2}, {"quoteLineId": "ql-b", "quantity": 3}]},
                )
        self.assertEqual(res.status_code, 200, res.text)
        expected = round(compute_shipping_price(300.0 * 2 + 200.0 * 3), 2)  # 1,200 g in all
        self.assertEqual(res.json()["deliveryCost"], expected)
        self.assertGreater(expected, compute_shipping_price(300.0 + 200.0))


class TestConfirmOrderLinksOnlyYourOwnAccount(unittest.IsolatedAsyncioTestCase):
    """#571 (found in #572's review): confirm-order let a legacy 'user'-role
    token create an order linked to another user's account."""

    def tearDown(self):
        app.dependency_overrides.clear()

    async def test_only_staff_may_link_an_order_to_another_users_account(self):
        from app.api.routes.auth import get_current_user_optional
        body = {"items": [{"quoteLineId": str(uuid.uuid4()), "quantity": 1}], "userId": "victim-1"}
        for role in ("customer", "user"):
            with self.subTest(role=role):
                app.dependency_overrides[get_current_user_optional] = lambda r=role: {"id": "attacker", "role": r}
                with patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as create:
                    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                        res = await client.post("/api/customers/confirm-order", json=body)
                self.assertEqual(res.status_code, 403, res.text)
                create.assert_not_awaited()


class TestCheckoutProjectIdGuard(unittest.IsolatedAsyncioTestCase):
    """Ensure unknown/stale projectId values never trigger orders_projectId_fkey 500s."""

    async def test_resolve_existing_project_id_handles_missing_and_existing_rows(self):
        from app.api.routes.customer import _resolve_existing_project_id

        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.project.find_unique = AsyncMock(return_value=None)
            self.assertIsNone(await _resolve_existing_project_id(None))
            mock_db.project.find_unique.assert_not_awaited()

            self.assertIsNone(await _resolve_existing_project_id("missing-proj-id"))
            mock_db.project.find_unique.assert_awaited_once_with(where={"id": "missing-proj-id"})

            mock_db.project.find_unique = AsyncMock(return_value=MagicMock(id="real-proj-id"))
            self.assertEqual(await _resolve_existing_project_id("real-proj-id"), "real-proj-id")

    async def test_confirm_order_leaves_the_project_check_to_order_creation(self):
        # create_order_from_quote_lines checks the project before it writes
        # projectId, so the route passes the id through without its own lookup.
        ql_id = str(uuid.uuid4())
        body = {"items": [{"quoteLineId": ql_id, "quantity": 1}], "projectId": "stale-local-project"}
        fake_order = MagicMock(
            id="ord-1",
            orderNumber="FW-TEST",
            status="model_confirmed",
            subtotal=100.0,
            taxAmount=18.0,
            deliveryCost=0.0,
            totalAmount=118.0,
            items=[],
        )
        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as create:
            mock_db.project.find_unique = AsyncMock(return_value=None)
            create.return_value = {
                "orderId": "ord-1",
                "orderNumber": "FW-TEST",
                "subtotal": 100.0,
                "taxAmount": 18.0,
                "totalAmount": 118.0,
                "order": fake_order,
            }
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/customers/confirm-order", json=body)

        self.assertEqual(res.status_code, 201, res.text)
        self.assertEqual(create.call_args.kwargs["project_id"], "stale-local-project")
        mock_db.project.find_unique.assert_not_awaited()

    async def test_checkout_of_an_existing_draft_drops_an_unknown_project_id(self):
        # The draft update writes the order row directly, so it is the one
        # path that must check the project itself (orders_projectId_fkey 500).
        from types import SimpleNamespace
        existing = SimpleNamespace(id="order-1", userId=None, subtotal=100.0,
                                   items=[SimpleNamespace(quantity=1, quoteLine=None)],
                                   reviewBeforePayment=False, projectId=None,
                                   status="model_confirmed", orderNumber="FW-TEST")
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=existing)
            mock_db.tx = _tx_to(mock_db)
            mock_db.project.find_unique = AsyncMock(return_value=None)
            mock_db.customer.find_unique = AsyncMock(return_value=None)
            mock_db.customer.create = AsyncMock(return_value=_customer_mock())
            mock_db.order.update = AsyncMock(return_value=MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None))
            body = _checkout_body()
            body.update({"orderId": "order-1", "cart": [], "projectId": "stale-local-project"})
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                res = await client.post("/api/customers/checkout", json=body)

        self.assertEqual(res.status_code, 201, res.text)
        data = mock_db.order.update.await_args_list[0].kwargs["data"]
        self.assertNotIn("projectId", data)
        mock_db.project.find_unique.assert_awaited_once_with(where={"id": "stale-local-project"})

    async def test_a_stale_project_id_is_neither_settled_nor_returned(self):
        # Both checkout branches: the project to settle and the projectId in
        # the response come from the checked id or the order's own, never
        # the raw body.projectId.
        from types import SimpleNamespace
        existing = SimpleNamespace(id="order-1", userId=None, subtotal=100.0,
                                   items=[SimpleNamespace(quantity=1, quoteLine=None)],
                                   reviewBeforePayment=False, projectId=None,
                                   status="model_confirmed", orderNumber="FW-TEST")
        for branch in ("existing draft", "new order"):
            with self.subTest(branch=branch), \
                 patch("app.api.routes.customer.db") as mock_db, \
                 patch("app.api.routes.customer.settle_project_after_order", new_callable=AsyncMock) as settle, \
                 patch("app.services.orders.create_order_from_quote_lines", new_callable=AsyncMock) as create:
                mock_db.project.find_unique = AsyncMock(return_value=None)
                mock_db.customer.find_unique = AsyncMock(return_value=None)
                mock_db.customer.create = AsyncMock(return_value=_customer_mock())
                mock_db.quotelineitem.find_many = AsyncMock(return_value=[])
                body = _checkout_body()
                body["projectId"] = "stale-local-project"
                if branch == "existing draft":
                    mock_db.order.find_unique = AsyncMock(return_value=existing)
                    mock_db.tx = _tx_to(mock_db)
                    mock_db.order.update = AsyncMock(
                        return_value=MagicMock(id="order-1", orderNumber="FW-TEST", projectId=None))
                    body.update({"orderId": "order-1", "cart": []})
                else:
                    create.return_value = {"order": MagicMock(id="o", orderNumber="FW-1", projectId=None),
                                           "orderId": "o", "orderNumber": "FW-1",
                                           "subtotal": 1.0, "taxAmount": 0.18, "totalAmount": 1.18}
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                    res = await client.post("/api/customers/checkout", json=body)

                self.assertEqual(res.status_code, 201, res.text)
                self.assertIsNone(res.json()["projectId"])
                settle.assert_not_awaited()
