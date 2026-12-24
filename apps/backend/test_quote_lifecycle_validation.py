"""
Tests for Issue #488: Quote Detail status endpoint lifecycle and ownership validation.
======================================================================================
Verifies:
1. Cannot approve quotes for orders in invalid lifecycle states (cancelled, in_production, paid, refunded).
2. Placed / model_confirmed orders can cleanly transition to quote_approved on quote acceptance.
3. Order ownership strictly validates userId for registered orders, preventing email claim bypass.
4. Project ownership strictly validates userId for registered projects, preventing email claim bypass.
5. Rejection of quotes with zero or invalid subtotal.
6. Order pricing synchronization failures raise HTTP 500 without being silently swallowed.
"""

import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from prisma.enums import OrderStatus, QuoteStatus

from app.api.routes.auth import get_current_user
from main import app

GID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ORDER_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
ITEM_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"

USER_A = {"id": "11111111-1111-1111-1111-111111111111", "email": "customer@example.com", "role": "customer"}
USER_B = {"id": "22222222-2222-2222-2222-222222222222", "email": "customer@example.com", "role": "customer"}
STAFF = {"id": "33333333-3333-3333-3333-333333333333", "email": "staff@example.com", "role": "internal"}


def mock_quote_line(i=1, **kw):
    base = {
        "id": f"0000000{i}-0000-0000-0000-000000000000",
        "quoteGroupId": GID,
        "status": "sent",
        "orderId": ORDER_ID,
        "projectId": None,
        "customerId": "cust-1",
        "calculatedPrice": 500.0,
        "quantity": 1,
        "taxAmount": 90.0,
        "shippingPrice": 0.0,
        "createdAt": datetime.now(timezone.utc),
    }
    base.update(kw)
    return SimpleNamespace(**base)


def _order(status, **kw):
    base = dict(id=ORDER_ID, orderNumber="FW-ORD-1", status=status, userId=USER_A["id"], items=[],
                customer=SimpleNamespace(email=USER_A["email"]))
    base.update(kw)
    return SimpleNamespace(**base)


def _tx(mock_db, changed=1):
    """db.tx() as an async context manager whose conditional line updates
    report `changed` rows; returns the transaction client."""
    tx = MagicMock()
    tx.quotelineitem.update_many = AsyncMock(return_value=changed)
    mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=tx)
    mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=None)
    return tx


class QuoteLifecycleValidationTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        app.dependency_overrides.pop(get_current_user, None)

    def as_user(self, user):
        app.dependency_overrides[get_current_user] = lambda: user

    async def _patch_group_status(self, group_id, status_val="accepted"):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return await c.patch(f"/api/quotes/groups/{group_id}/status", json={"status": status_val})

    async def _patch_single_status(self, item_id, status_val="accepted"):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return await c.patch(f"/api/quotes/{item_id}/status", json={"status": status_val})

    @patch("app.api.routes.quotes.db")
    async def test_accept_quote_group_rejects_cancelled_order(self, mock_db):
        """Issue #488 Step 1: Customer cannot accept quote for a cancelled order."""
        self.as_user(USER_A)
        items = [mock_quote_line(1)]
        mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
        mock_order = SimpleNamespace(
            id=ORDER_ID,
            orderNumber="FW-ORD-1",
            status="cancelled",
            userId=USER_A["id"],
            items=[],
            customer=SimpleNamespace(email=USER_A["email"]),
        )
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 409, res.text)
        self.assertIn("Order status: Cancelled", res.text)

    @patch("app.api.routes.quotes.db")
    async def test_accept_quote_group_rejects_in_production_order(self, mock_db):
        """Customer cannot accept quote for an order already in production."""
        self.as_user(USER_A)
        items = [mock_quote_line(1)]
        mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
        mock_order = SimpleNamespace(
            id=ORDER_ID,
            orderNumber="FW-ORD-1",
            status="in_production",
            userId=USER_A["id"],
            items=[],
            customer=SimpleNamespace(email=USER_A["email"]),
        )
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 409, res.text)
        self.assertIn("Order status: In production", res.text)
        self.assertNotIn("in_production", res.text)  # never the raw status

    @patch("app.api.routes.quotes.db")
    async def test_accept_quote_group_rejects_paid_or_refunded_order(self, mock_db):
        """Customer cannot accept quote for paid or refunded orders."""
        self.as_user(USER_A)
        for bad_status in ("paid", "refunded"):
            items = [mock_quote_line(1)]
            mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
            mock_order = SimpleNamespace(
                id=ORDER_ID,
                orderNumber="FW-ORD-1",
                status=bad_status,
                userId=USER_A["id"],
                items=[],
                customer=SimpleNamespace(email=USER_A["email"]),
            )
            mock_db.order.find_unique = AsyncMock(return_value=mock_order)

            res = await self._patch_group_status(GID, "accepted")
            self.assertEqual(res.status_code, 409, f"Status {bad_status} should return 409: {res.text}")

    @patch("app.api.routes.quotes._sync_order_pricing_from_quotes")
    @patch("app.api.routes.quotes.db")
    async def test_accept_quote_group_succeeds_for_placed_order(self, mock_db, mock_sync):
        """Placed orders transition cleanly to quote_approved upon quote acceptance."""
        self.as_user(USER_A)
        items = [mock_quote_line(1)]
        mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
        mock_order = SimpleNamespace(
            id=ORDER_ID,
            orderNumber="FW-ORD-1",
            status="placed",
            userId=USER_A["id"],
            items=[],
            customer=SimpleNamespace(email=USER_A["email"]),
        )
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)
        mock_tx = _tx(mock_db)
        mock_sync.return_value = None

        with patch("app.api.routes.quotes._serialize_line_item", return_value={"id": items[0].id, "status": "accepted"}):
            res = await self._patch_group_status(GID, "accepted")

        self.assertEqual(res.status_code, 200, res.text)
        # The order is re-priced inside the same transaction as the accept.
        mock_sync.assert_awaited_once_with(ORDER_ID, new_status="quote_approved", accepted_lines=items, client=mock_tx)
        # Each line is accepted only if its status is still the one read.
        mock_tx.quotelineitem.update_many.assert_awaited_once()
        self.assertEqual(mock_tx.quotelineitem.update_many.await_args.kwargs["where"], {"id": items[0].id, "status": "sent"})

    @patch("app.api.routes.quotes.db")
    async def test_accept_single_quote_rejects_cancelled_order(self, mock_db):
        """Single quote line acceptance rejects cancelled orders."""
        self.as_user(USER_A)
        item = mock_quote_line(1, id=ITEM_ID, quoteGroupId=None)
        mock_db.quotelineitem.find_unique = AsyncMock(return_value=item)
        mock_order = SimpleNamespace(
            id=ORDER_ID,
            orderNumber="FW-ORD-1",
            status="cancelled",
            userId=USER_A["id"],
            items=[],
            customer=SimpleNamespace(email=USER_A["email"]),
        )
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        res = await self._patch_single_status(ITEM_ID, "accepted")
        self.assertEqual(res.status_code, 409, res.text)

    @patch("app.api.routes.quotes.db")
    async def test_ownership_enforces_user_id_and_rejects_email_claim_bypass(self, mock_db):
        """Issue #488 Gap 2: Registered user order cannot be claimed or modified by another user via email matching."""
        # USER_B has matching email but different userId than order.userId (USER_A)
        self.as_user(USER_B)
        item = mock_quote_line(1)
        mock_db.quotelineitem.find_many = AsyncMock(return_value=[item])
        mock_order = SimpleNamespace(
            id=ORDER_ID,
            orderNumber="FW-ORD-1",
            status="placed",
            userId=USER_A["id"],  # Owned by USER_A
            items=[],
            customer=SimpleNamespace(email=USER_B["email"]),  # Same email!
        )
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 403, res.text)

    @patch("app.api.routes.quotes.db")
    async def test_project_ownership_enforces_user_id_and_rejects_email_claim_bypass(self, mock_db):
        """Registered user project cannot be claimed or modified by another user via email matching."""
        self.as_user(USER_B)
        item = mock_quote_line(1, orderId=None, projectId="proj-1")
        mock_db.quotelineitem.find_many = AsyncMock(return_value=[item])
        mock_project = SimpleNamespace(
            id="proj-1",
            userId=USER_A["id"],  # Owned by USER_A
            customerEmail=USER_B["email"],  # Same email!
        )
        mock_db.project.find_unique = AsyncMock(return_value=mock_project)

        res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 403, res.text)

    @patch("app.api.routes.quotes.db")
    async def test_accept_quote_rejects_zero_or_negative_subtotal(self, mock_db):
        """Issue #488 Gap 3: Cannot accept quote with ₹0 or invalid subtotal."""
        self.as_user(USER_A)
        item = mock_quote_line(1, calculatedPrice=0.0)
        mock_db.quotelineitem.find_many = AsyncMock(return_value=[item])
        mock_order = SimpleNamespace(
            id=ORDER_ID,
            orderNumber="FW-ORD-1",
            status="placed",
            userId=USER_A["id"],
            items=[],
            customer=SimpleNamespace(email=USER_A["email"]),
        )
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)

        res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 400, res.text)
        self.assertTrue("zero" in res.text.lower() or "invalid" in res.text.lower())

    @patch("app.api.routes.quotes._sync_order_pricing_from_quotes", side_effect=Exception("Database sync deadlocked"))
    @patch("app.api.routes.quotes.db")
    async def test_sync_failure_raises_500_without_swallowing_error(self, mock_db, mock_sync):
        """Issue #488 Gap 4: If order pricing sync fails, error is NOT swallowed and API returns HTTP 500."""
        self.as_user(USER_A)
        items = [mock_quote_line(1)]
        mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
        mock_order = SimpleNamespace(
            id=ORDER_ID,
            orderNumber="FW-ORD-1",
            status="placed",
            userId=USER_A["id"],
            items=[],
            customer=SimpleNamespace(email=USER_A["email"]),
        )
        mock_db.order.find_unique = AsyncMock(return_value=mock_order)
        _tx(mock_db)

        res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 500, res.text)
        # No internal error text reaches the customer (#429).
        self.assertNotIn("deadlocked", res.text)
        # The sync ran inside the transaction, so its failure rolls the
        # accepted lines back: nothing is left half-accepted.
        exc_type = mock_db.tx.return_value.__aexit__.await_args.args[0]
        self.assertIs(exc_type, Exception)

    @patch("app.api.routes.quotes._sync_order_pricing_from_quotes")
    @patch("app.api.routes.quotes.db")
    async def test_a_line_that_changed_meanwhile_is_not_accepted(self, mock_db, mock_sync):
        """Two accepts at once, or a staff cancel in between: the conditional
        update matches nothing, the request is a 409 and the order isn't touched."""
        self.as_user(USER_A)
        items = [mock_quote_line(1)]
        mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
        mock_db.order.find_unique = AsyncMock(return_value=_order("placed"))
        _tx(mock_db, changed=0)

        res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 409, res.text)
        mock_sync.assert_not_awaited()

    @patch("app.api.routes.quotes._sync_order_pricing_from_quotes")
    @patch("app.api.routes.quotes.db")
    async def test_a_zero_rupee_line_is_accepted_when_the_quote_total_is_positive(self, mock_db, mock_sync):
        """Rs 0 lines are allowed on purpose (validate_quote_invariants); only an
        all-zero quote is refused."""
        self.as_user(USER_A)
        items = [mock_quote_line(1, calculatedPrice=0.0), mock_quote_line(2, calculatedPrice=400.0)]
        mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
        mock_db.order.find_unique = AsyncMock(return_value=_order("placed"))
        _tx(mock_db)

        with patch("app.api.routes.quotes._serialize_line_item", return_value={"id": "x"}):
            res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 200, res.text)
        mock_sync.assert_awaited_once()

    @patch("app.api.routes.quotes._sync_order_pricing_from_quotes")
    @patch("app.api.routes.quotes.db")
    async def test_guest_order_from_the_callers_own_project_can_be_accepted(self, mock_db, mock_sync):
        """A guest order (no userId) whose email doesn't match still falls
        through to the project check, as on main: the caller owns the project."""
        self.as_user(USER_A)
        items = [mock_quote_line(1, projectId="proj-1", customerId=None)]
        mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
        guest = _order("placed", userId=None, customer=SimpleNamespace(email="someone-else@example.com"))
        mock_db.order.find_unique = AsyncMock(return_value=guest)
        mock_db.project.find_unique = AsyncMock(return_value=SimpleNamespace(id="proj-1", userId=USER_A["id"], customerEmail=None))
        _tx(mock_db)

        with patch("app.api.routes.quotes._serialize_line_item", return_value={"id": "x"}):
            res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 200, res.text)

    @patch("app.api.routes.quotes._sync_order_pricing_from_quotes")
    @patch("app.api.routes.quotes.db")
    async def test_guest_order_with_no_matching_owner_is_refused(self, mock_db, mock_sync):
        self.as_user(USER_A)
        items = [mock_quote_line(1, customerId=None)]
        mock_db.quotelineitem.find_many = AsyncMock(return_value=items)
        guest = _order("placed", userId=None, customer=SimpleNamespace(email="someone-else@example.com"))
        mock_db.order.find_unique = AsyncMock(return_value=guest)
        _tx(mock_db)

        res = await self._patch_group_status(GID, "accepted")
        self.assertEqual(res.status_code, 403, res.text)
        mock_sync.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
