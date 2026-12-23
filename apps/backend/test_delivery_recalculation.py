"""
Tests for Issue #480: Delivery fee recalculation when parts are removed,
rejected from a revised quote, or marked unprintable.
"""

import os
import unittest
from types import SimpleNamespace
from fastapi import HTTPException
from unittest.mock import patch, AsyncMock

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.services.money import (
    compute_shipping_price,
    calculate_order_delivery_cost,
    DEFAULT_GST_RATE,
)
from app.services.review_stage import is_unprintable
from app.api.routes.customer import remove_item_from_order, _sum_existing_order_weight_grams
from app.api.routes.quotes import _sync_order_pricing_from_quotes


class DummyQuoteLine:
    def __init__(
        self,
        id="ql-1",
        calculatedPrice=100.0,
        quantity=1,
        filamentGrams=100.0,
        folderPath="/f1",
    ):
        self.id = id
        self.calculatedPrice = calculatedPrice
        self.quantity = quantity
        self.filamentGrams = filamentGrams
        self.folderPath = folderPath


class DummyOrderItem:
    def __init__(
        self,
        id="oi-1",
        orderId="ord-1",
        unitPrice=100.0,
        totalPrice=100.0,
        quantity=1,
        quoteLineId="ql-1",
        quoteLine=None,
        filamentGrams=None,
        reviewReason=None,
        fileName="part.stl",
        folderPath="/f1",
    ):
        self.id = id
        self.orderId = orderId
        self.unitPrice = unitPrice
        self.totalPrice = totalPrice
        self.quantity = quantity
        self.quoteLineId = quoteLineId
        self.quoteLine = quoteLine or (
            DummyQuoteLine(id=quoteLineId, filamentGrams=filamentGrams)
            if filamentGrams is not None
            else None
        )
        self.filamentGrams = filamentGrams
        self.reviewReason = reviewReason
        self.fileName = fileName
        self.folderPath = folderPath


class DummyOrder:
    def __init__(
        self,
        id="ord-1",
        deliveryMethod="standard",
        deliveryCost=0.0,
        subtotal=0.0,
        taxAmount=0.0,
        totalAmount=0.0,
        items=None,
        status="model_confirmed",
        orderNumber="FW-480",
        userId=None,
    ):
        self.id = id
        self.deliveryMethod = deliveryMethod
        self.deliveryCost = deliveryCost
        self.subtotal = subtotal
        self.taxAmount = taxAmount
        self.totalAmount = totalAmount
        self.items = items or []
        self.status = status
        self.orderNumber = orderNumber
        self.userId = userId


class TestDeliveryRecalculationUnit(unittest.TestCase):
    def test_unchanged_order_matches_checkout_weight_and_shipping_formula(self):
        items = [
            DummyOrderItem(id="oi-1", quantity=2, filamentGrams=1000.0, unitPrice=200.0, totalPrice=400.0),
            DummyOrderItem(id="oi-2", quantity=1, filamentGrams=2000.0, unitPrice=300.0, totalPrice=300.0),
        ]
        order = DummyOrder(deliveryMethod="standard", items=items)
        checkout_grams = _sum_existing_order_weight_grams(items)
        expected_shipping = compute_shipping_price(checkout_grams)
        self.assertEqual(calculate_order_delivery_cost(order, items), expected_shipping)
        self.assertAlmostEqual(expected_shipping, 384.0)

    def test_zero_rupee_printable_part_still_contributes_weight(self):
        # Goodwill Rs 0 printable part with 2000g must still contribute to shipping weight
        zero_price_part = DummyOrderItem(
            id="oi-free",
            quantity=1,
            unitPrice=0.0,
            totalPrice=0.0,
            filamentGrams=2000.0,
            reviewReason="Goodwill replacement",
        )
        order = DummyOrder(deliveryMethod="standard", items=[zero_price_part])
        # 2000g * 1.2 / 1000 * 80 = 192.0
        self.assertAlmostEqual(calculate_order_delivery_cost(order, [zero_price_part]), 192.0)

    def test_unprintable_part_excluded_by_structured_flag_or_reason_code(self):
        heavy_unprintable = DummyOrderItem(
            id="oi-heavy",
            quantity=1,
            unitPrice=0.0,
            totalPrice=0.0,
            filamentGrams=5000.0,
            reviewReason="cannot_print",
        )
        light_printable = DummyOrderItem(
            id="oi-light",
            quantity=1,
            unitPrice=150.0,
            totalPrice=150.0,
            filamentGrams=100.0,
        )
        order = DummyOrder(deliveryMethod="standard", items=[heavy_unprintable, light_printable])
        # Only light_printable (100g) remains -> hits minimum shipping Rs 40
        self.assertAlmostEqual(
            calculate_order_delivery_cost(order, [heavy_unprintable, light_printable]),
            40.0,
        )

    def test_is_unprintable_uses_the_structured_reason_not_free_text(self):
        self.assertTrue(is_unprintable(DummyOrderItem(reviewReason="cannot_print")))
        self.assertFalse(is_unprintable(DummyOrderItem()))
        self.assertFalse(is_unprintable(DummyQuoteLine()))
        # Free-text notes must NOT trigger unprintable detection
        self.assertFalse(is_unprintable(DummyOrderItem(reviewReason="Needs a manual review")))
        self.assertFalse(is_unprintable(DummyOrderItem(reviewReason="Cannot be printed without support check")))

    def test_all_parts_removed_or_unprintable_returns_zero(self):
        order = DummyOrder(deliveryMethod="standard")
        self.assertEqual(calculate_order_delivery_cost(order, []), 0.0)
        unprintable = DummyOrderItem(reviewReason="cannot_print", filamentGrams=3000.0)
        self.assertEqual(calculate_order_delivery_cost(order, [unprintable]), 0.0)

    def test_pickup_always_returns_zero(self):
        heavy = DummyOrderItem(quantity=2, filamentGrams=5000.0, unitPrice=500.0, totalPrice=1000.0)
        order = DummyOrder(deliveryMethod="pickup", items=[heavy])
        self.assertEqual(calculate_order_delivery_cost(order, [heavy]), 0.0)


class TestDeliveryRecalculationRoutes(unittest.IsolatedAsyncioTestCase):
    @patch("app.api.routes.customer.db")
    async def test_remove_item_from_order_recalculates_delivery_and_totals(self, mock_db):
        light_item = DummyOrderItem(
            id="i1", orderId="ord-1", unitPrice=300.0, totalPrice=300.0, quantity=1, filamentGrams=500.0
        )
        heavy_item = DummyOrderItem(
            id="i2", orderId="ord-1", unitPrice=700.0, totalPrice=700.0, quantity=1, filamentGrams=2500.0,
            quoteLineId="ql-heavy",
        )
        order = DummyOrder(
            id="ord-1",
            status="model_confirmed",
            deliveryMethod="standard",
            deliveryCost=288.0,
            subtotal=1000.0,
            taxAmount=180.0,
            totalAmount=1468.0,
            items=[light_item, heavy_item],
        )

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.orderitem.delete = AsyncMock()
        mock_db.orderitem.find_many = AsyncMock(return_value=[light_item])
        mock_db.order.update = AsyncMock()
        # The delete runs under the order lock in a transaction (#402).
        mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=mock_db)
        mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_db.query_raw = AsyncMock(return_value=[])
        mock_db.orderitem.count = AsyncMock(return_value=2)
        mock_db.quotelineitem.find_unique = AsyncMock(return_value=SimpleNamespace(id="ql-heavy", orderId="ord-1"))
        mock_db.quotelineitem.update = AsyncMock()

        res = await remove_item_from_order("ord-1", "i2", current_user=None)
        self.assertTrue(res["success"])
        # #574: the removed part's quote line goes back to draft and off the order.
        mock_db.quotelineitem.update.assert_awaited_once()
        line_kwargs = mock_db.quotelineitem.update.await_args.kwargs
        self.assertEqual(line_kwargs["where"], {"id": "ql-heavy"})
        self.assertEqual(line_kwargs["data"], {"status": "draft", "order": {"disconnect": True}})

        update_data = mock_db.order.update.call_args[1]["data"]
        # 500g * 1.2 / 1000 * 80 = 48.0
        self.assertEqual(update_data["subtotal"], 300.0)
        self.assertEqual(update_data["subtotalPaise"], 30000)
        self.assertEqual(update_data["taxAmount"], 54.0)
        self.assertEqual(update_data["taxAmountPaise"], 5400)
        self.assertEqual(update_data["deliveryCost"], 48.0)
        self.assertEqual(update_data["deliveryCostPaise"], 4800)
        self.assertEqual(update_data["totalAmount"], 402.0)
        self.assertEqual(update_data["totalAmountPaise"], 40200)

    @patch("app.api.routes.customer.db")
    async def test_a_quote_line_on_another_order_is_not_touched_574(self, mock_db):
        """Only a line still linked to this order is released."""
        a = DummyOrderItem(id="i1", orderId="ord-1", quoteLineId="ql-a")
        b = DummyOrderItem(id="i2", orderId="ord-1", quoteLineId="ql-b")
        order = DummyOrder(id="ord-1", status="model_confirmed", deliveryMethod="pickup", items=[a, b])
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.orderitem.delete = AsyncMock()
        mock_db.orderitem.find_many = AsyncMock(return_value=[a])
        mock_db.order.update = AsyncMock()
        mock_db.tx.return_value.__aenter__ = AsyncMock(return_value=mock_db)
        mock_db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_db.query_raw = AsyncMock(return_value=[])
        mock_db.orderitem.count = AsyncMock(return_value=2)
        mock_db.quotelineitem.find_unique = AsyncMock(return_value=SimpleNamespace(id="ql-b", orderId="other-order"))
        mock_db.quotelineitem.update = AsyncMock()

        res = await remove_item_from_order("ord-1", "i2", current_user=None)
        self.assertTrue(res["success"])
        mock_db.quotelineitem.update.assert_not_awaited()

    @patch("app.api.routes.customer.db")
    async def test_the_only_item_cannot_be_removed(self, mock_db):
        """#402: removing the last part used to leave an empty Rs 0 order
        (subtotal 0, delivery 0). It is now refused and nothing changes.
        An empty order's delivery is still 0: see
        test_all_parts_removed_or_unprintable_returns_zero."""
        only_item = DummyOrderItem(
            id="i1", orderId="ord-1", unitPrice=300.0, totalPrice=300.0, quantity=1, filamentGrams=500.0
        )
        order = DummyOrder(
            id="ord-1",
            status="model_confirmed",
            deliveryMethod="standard",
            deliveryCost=48.0,
            items=[only_item],
        )
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.orderitem.delete = AsyncMock()
        mock_db.orderitem.find_many = AsyncMock(return_value=[])
        mock_db.order.update = AsyncMock()

        with self.assertRaises(HTTPException) as ctx:
            await remove_item_from_order("ord-1", "i1", current_user=None)
        self.assertEqual(ctx.exception.status_code, 409)
        mock_db.orderitem.delete.assert_not_awaited()
        mock_db.order.update.assert_not_awaited()

    @patch("app.api.routes.quotes.db")
    async def test_sync_order_pricing_from_quotes_recalculates_delivery_on_partial_accept(self, mock_db):
        ql_light = DummyQuoteLine(id="ql-a", calculatedPrice=300.0, quantity=1, filamentGrams=500.0, folderPath="/a")
        order = DummyOrder(
            id="ord-1",
            status="placed",
            deliveryMethod="standard",
            deliveryCost=288.0,
            subtotal=1000.0,
            taxAmount=180.0,
            totalAmount=1468.0,
        )

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.order.update = AsyncMock()
        mock_db.orderitem.update = AsyncMock()

        await _sync_order_pricing_from_quotes("ord-1", new_status="quote_approved", accepted_lines=[ql_light])

        update_data = mock_db.order.update.call_args[1]["data"]
        self.assertEqual(update_data["subtotal"], 300.0)
        self.assertEqual(update_data["taxAmount"], 54.0)
        self.assertEqual(update_data["deliveryCost"], 48.0)
        self.assertEqual(update_data["deliveryCostPaise"], 4800)
        self.assertEqual(update_data["totalAmount"], 402.0)
        self.assertEqual(update_data["totalAmountPaise"], 40200)
        self.assertEqual(update_data["status"], "quote_approved")

    @patch("app.api.routes.quotes.db")
    async def test_sync_order_pricing_from_quotes_pickup_remains_zero(self, mock_db):
        ql = DummyQuoteLine(id="ql-a", calculatedPrice=300.0, quantity=1, filamentGrams=5000.0, folderPath="/a")
        order = DummyOrder(id="ord-1", status="placed", deliveryMethod="pickup", deliveryCost=0.0)
        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.order.update = AsyncMock()
        mock_db.orderitem.update = AsyncMock()

        await _sync_order_pricing_from_quotes("ord-1", new_status="quote_approved", accepted_lines=[ql])

        update_data = mock_db.order.update.call_args[1]["data"]
        self.assertEqual(update_data["deliveryCost"], 0.0)
        self.assertEqual(update_data["deliveryCostPaise"], 0)
        self.assertEqual(update_data["totalAmount"], round(300.0 + 300.0 * DEFAULT_GST_RATE, 2))


if __name__ == "__main__":
    unittest.main()
