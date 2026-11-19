"""
Tests for Issue #480: Delivery fee recalculation when parts are excluded or marked unprintable.

Validates that:
1. Multiple parts initially produce a delivery fee based on their combined weight.
2. One heavy part is excluded/marked unprintable; delivery is recalculated using only the remaining part.
3. Quantities are included in the remaining weight calculation.
4. All parts excluded or marked unprintable causes delivery fee to become 0.0.
5. A single remaining part pays the configured minimum shipping charge (Rs 40).
6. Missing or zero weight does not crash recalculation and falls back gracefully.
7. Pickup delivery method always returns 0.0 regardless of weight.
8. Customer route (update_order_item_review, remove_item_from_order) and quote route
   (_sync_order_pricing_from_quotes) produce the exact same delivery calculation.
9. Repeating recalculation is idempotent and does not compound or reuse stale delivery fees.
10. Tax and total are calculated consistently from new subtotal + recalculated delivery.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock, MagicMock
from app.services.money import (
    compute_shipping_price,
    calculate_order_delivery_cost,
    is_unprintable,
    to_paise,
    DEFAULT_GST_RATE,
    SHIPPING_MINIMUM,
)
from app.api.routes.customer import update_order_item_review, OrderItemReviewUpdate, remove_item_from_order
from app.api.routes.quotes import _sync_order_pricing_from_quotes


class DummyQuoteLine:
    def __init__(self, id="ql-1", calculatedPrice=100.0, quantity=1, filamentGrams=100.0, folderPath="/f1", cannotPrint=False, reviewReason=None):
        self.id = id
        self.calculatedPrice = calculatedPrice
        self.quantity = quantity
        self.filamentGrams = filamentGrams
        self.folderPath = folderPath
        self.cannotPrint = cannotPrint
        self.reviewReason = reviewReason
        self.configJson = {"cannotPrint": True} if cannotPrint else {}


class DummyOrderItem:
    def __init__(self, id="oi-1", orderId="ord-1", unitPrice=100.0, totalPrice=100.0, quantity=1,
                 quoteLineId="ql-1", quoteLine=None, filamentGrams=None, reviewReason=None, operatorNotes=None, cannotPrint=False, fileName="part.stl", folderPath="/f1"):
        self.id = id
        self.orderId = orderId
        self.unitPrice = unitPrice
        self.totalPrice = totalPrice
        self.quantity = quantity
        self.quoteLineId = quoteLineId
        self.quoteLine = quoteLine or (DummyQuoteLine(id=quoteLineId, filamentGrams=filamentGrams) if filamentGrams is not None else None)
        self.filamentGrams = filamentGrams
        self.reviewReason = reviewReason
        self.operatorNotes = operatorNotes
        self.cannotPrint = cannotPrint
        self.fileName = fileName
        self.folderPath = folderPath

    def dict(self):
        return {
            "id": self.id,
            "orderId": self.orderId,
            "unitPrice": self.unitPrice,
            "totalPrice": self.totalPrice,
            "quantity": self.quantity,
            "reviewReason": self.reviewReason,
            "operatorNotes": self.operatorNotes,
            "fileName": self.fileName,
        }


class DummyOrder:
    def __init__(self, id="ord-1", deliveryMethod="courier", deliveryCost=0.0, subtotal=0.0, taxAmount=0.0, totalAmount=0.0, items=None, status="placed", orderNumber="FW-480", userId=None):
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
        self.quoteLineItems = []
        self.reviewBeforePayment = True


class TestDeliveryRecalculationUnit(unittest.TestCase):
    """Unit tests for calculate_order_delivery_cost and is_unprintable helpers."""

    def test_combined_weight_multiple_parts(self):
        # Part A: 1000g x 2 = 2000g; Part B: 2000g x 1 = 2000g -> total 4000g
        # Gross = 4000 * 1.2 / 1000 = 4.8 kg. Shipping = 4.8 * 80 = 384.0
        part_a = DummyOrderItem(id="a", filamentGrams=1000.0, quantity=2)
        part_b = DummyOrderItem(id="b", filamentGrams=2000.0, quantity=1)
        order = DummyOrder(deliveryMethod="courier")

        cost = calculate_order_delivery_cost(order, [part_a, part_b])
        self.assertEqual(cost, 384.0)

    def test_exclude_unprintable_part_recalculates_on_remaining_part_only(self):
        # Part A: 1000g x 2 = 2000g; Part B: 2000g (unprintable)
        # Remaining printable: 2000g -> Gross = 2.4 kg. Shipping = 2.4 * 80 = 192.0
        part_a = DummyOrderItem(id="a", filamentGrams=1000.0, quantity=2)
        part_b = DummyOrderItem(id="b", filamentGrams=2000.0, quantity=1, reviewReason="Cannot be printed: Thin wall")
        order = DummyOrder(deliveryMethod="courier", deliveryCost=384.0)

        cost = calculate_order_delivery_cost(order, [part_a, part_b])
        self.assertEqual(cost, 192.0)

    def test_quantities_included_in_weight_calculation(self):
        part_single = DummyOrderItem(filamentGrams=500.0, quantity=1)
        part_triple = DummyOrderItem(filamentGrams=500.0, quantity=3)
        order = DummyOrder(deliveryMethod="courier")

        # 500g: 500 * 1.2 / 1000 = 0.6 kg -> 0.6 * 80 = 48.0
        cost_single = calculate_order_delivery_cost(order, [part_single])
        self.assertEqual(cost_single, 48.0)

        # 1500g: 1500 * 1.2 / 1000 = 1.8 kg -> 1.8 * 80 = 144.0
        cost_triple = calculate_order_delivery_cost(order, [part_triple])
        self.assertEqual(cost_triple, 144.0)

    def test_all_parts_excluded_delivery_becomes_zero(self):
        part_unp1 = DummyOrderItem(filamentGrams=1000.0, quantity=1, reviewReason="Cannot be printed: Too thin")
        part_unp2 = DummyOrderItem(filamentGrams=2000.0, quantity=1, cannotPrint=True)
        order = DummyOrder(deliveryMethod="courier", deliveryCost=384.0)

        cost = calculate_order_delivery_cost(order, [part_unp1, part_unp2])
        self.assertEqual(cost, 0.0)

        # Empty items list also returns 0.0
        cost_empty = calculate_order_delivery_cost(order, [])
        self.assertEqual(cost_empty, 0.0)

        # Subtotal <= 0 also returns 0.0
        cost_zero_subtotal = calculate_order_delivery_cost(order, [DummyOrderItem(filamentGrams=1000.0)], subtotal=0.0)
        self.assertEqual(cost_zero_subtotal, 0.0)

    def test_single_remaining_part_pays_minimum_shipping(self):
        # Tiny part: 5 grams -> 5 * 1.2 / 1000 = 0.006 kg -> 0.006 * 80 = 0.48 -> floor 40.0
        tiny_part = DummyOrderItem(filamentGrams=5.0, quantity=1)
        order = DummyOrder(deliveryMethod="courier")

        cost = calculate_order_delivery_cost(order, [tiny_part])
        self.assertEqual(cost, SHIPPING_MINIMUM)
        self.assertEqual(cost, 40.0)

    def test_missing_or_zero_weight_does_not_crash(self):
        # filamentGrams is None, no quoteLine
        missing_weight_part = DummyOrderItem(filamentGrams=None, quoteLine=None, quantity=1)
        zero_weight_part = DummyOrderItem(filamentGrams=0.0, quantity=1)
        order = DummyOrder(deliveryMethod="courier")

        cost_missing = calculate_order_delivery_cost(order, [missing_weight_part])
        self.assertEqual(cost_missing, 40.0)

        cost_zero = calculate_order_delivery_cost(order, [zero_weight_part])
        self.assertEqual(cost_zero, 40.0)

    def test_pickup_delivery_method_is_always_zero(self):
        heavy_part = DummyOrderItem(filamentGrams=50000.0, quantity=5)
        order_pickup = DummyOrder(deliveryMethod="pickup")

        cost = calculate_order_delivery_cost(order_pickup, [heavy_part])
        self.assertEqual(cost, 0.0)

    def test_recalculation_is_idempotent(self):
        part = DummyOrderItem(filamentGrams=1000.0, quantity=2)  # 2000g -> 192.0
        order = DummyOrder(deliveryMethod="courier", deliveryCost=999.0)

        run1 = calculate_order_delivery_cost(order, [part])
        order.deliveryCost = run1
        run2 = calculate_order_delivery_cost(order, [part])
        order.deliveryCost = run2
        run3 = calculate_order_delivery_cost(order, [part])

        self.assertEqual(run1, 192.0)
        self.assertEqual(run2, 192.0)
        self.assertEqual(run3, 192.0)

    def test_quote_lines_weight_source(self):
        # Verify QuoteLineItem objects work directly as well as OrderItem objects
        ql1 = DummyQuoteLine(id="ql1", filamentGrams=1000.0, quantity=2, calculatedPrice=500.0)
        ql2 = DummyQuoteLine(id="ql2", filamentGrams=2000.0, quantity=1, calculatedPrice=800.0)
        order = DummyOrder(deliveryMethod="standard")

        cost = calculate_order_delivery_cost(order, [ql1, ql2])
        self.assertEqual(cost, 384.0)

        # Excluding ql2
        cost_remaining = calculate_order_delivery_cost(order, [ql1])
        self.assertEqual(cost_remaining, 192.0)


class TestDeliveryRecalculationRoutes(unittest.IsolatedAsyncioTestCase):
    """End-to-end route tests for customer item review, removal, and quote sync recalculation."""

    async def asyncSetUp(self):
        self.patcher_payment = patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False))
        self.patcher_payment.start()

    async def asyncTearDown(self):
        self.patcher_payment.stop()

    @patch("app.api.routes.customer.db")
    async def test_update_order_item_review_recalculates_delivery_on_cannot_print(self, mock_db):
        """Marking an item cannotPrint recalculates delivery from the remaining printable item only."""
        item1 = DummyOrderItem(id="i1", orderId="ord-1", unitPrice=500.0, totalPrice=500.0, quantity=1, filamentGrams=1000.0, fileName="keep.stl")
        item2 = DummyOrderItem(id="i2", orderId="ord-1", unitPrice=1000.0, totalPrice=1000.0, quantity=1, filamentGrams=2000.0, fileName="broken.stl")

        # Initial order with 2 items: 3000g total -> delivery = 288.0
        order = DummyOrder(
            id="ord-1",
            deliveryMethod="courier",
            deliveryCost=288.0,
            subtotal=1500.0,
            taxAmount=270.0,
            totalAmount=2058.0,
            items=[item1, item2],
        )

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.orderitem.update = AsyncMock()
        mock_db.order.update = AsyncMock()
        mock_db.activitylog.create = AsyncMock()

        item2_zeroed = DummyOrderItem(
            id="i2", orderId="ord-1", unitPrice=0.0, totalPrice=0.0, quantity=1,
            filamentGrams=2000.0, reviewReason="Cannot be printed: Thin wall", fileName="broken.stl"
        )
        mock_db.orderitem.find_many = AsyncMock(return_value=[item1, item2_zeroed])
        mock_db.orderitem.find_unique = AsyncMock(return_value=item2_zeroed)

        body = OrderItemReviewUpdate(cannotPrint=True, note="Thin wall")
        result = await update_order_item_review("ord-1", "i2", body, current_user={"id": "staff-1", "role": "admin"})

        self.assertTrue(result["success"])
        # Verify db.order.update received recalculated deliveryCost
        # Remaining item1: 1000g -> gross = 1.2kg -> shipping = 1.2 * 80 = 96.0
        mock_db.order.update.assert_called_once()
        update_data = mock_db.order.update.call_args[1]["data"]

        self.assertEqual(update_data["subtotal"], 500.0)
        self.assertEqual(update_data["subtotalPaise"], 50000)
        self.assertEqual(update_data["taxAmount"], 90.0)
        self.assertEqual(update_data["taxAmountPaise"], 9000)
        self.assertEqual(update_data["deliveryCost"], 96.0)
        self.assertEqual(update_data["deliveryCostPaise"], 9600)
        self.assertEqual(update_data["totalAmount"], 686.0)  # 500 + 90 + 96 = 686
        self.assertEqual(update_data["totalAmountPaise"], 68600)

    @patch("app.api.routes.customer.db")
    async def test_update_order_item_review_all_unprintable_zeros_delivery(self, mock_db):
        """Marking the only item cannotPrint zeroes out subtotal, tax, and delivery cost."""
        item = DummyOrderItem(id="i1", orderId="ord-1", unitPrice=500.0, totalPrice=500.0, quantity=1, filamentGrams=1000.0)
        order = DummyOrder(id="ord-1", deliveryMethod="courier", deliveryCost=96.0, subtotal=500.0, taxAmount=90.0, totalAmount=686.0, items=[item])

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.orderitem.update = AsyncMock()
        mock_db.order.update = AsyncMock()
        mock_db.activitylog.create = AsyncMock()

        item_zeroed = DummyOrderItem(id="i1", orderId="ord-1", unitPrice=0.0, totalPrice=0.0, quantity=1, filamentGrams=1000.0, reviewReason="Cannot be printed: Broken mesh")
        mock_db.orderitem.find_many = AsyncMock(return_value=[item_zeroed])
        mock_db.orderitem.find_unique = AsyncMock(return_value=item_zeroed)

        body = OrderItemReviewUpdate(cannotPrint=True, note="Broken mesh")
        result = await update_order_item_review("ord-1", "i1", body, current_user={"id": "staff-1", "role": "admin"})

        self.assertTrue(result["success"])
        mock_db.order.update.assert_called_once()
        update_data = mock_db.order.update.call_args[1]["data"]

        self.assertEqual(update_data["subtotal"], 0.0)
        self.assertEqual(update_data["subtotalPaise"], 0)
        self.assertEqual(update_data["taxAmount"], 0.0)
        self.assertEqual(update_data["taxAmountPaise"], 0)
        self.assertEqual(update_data["deliveryCost"], 0.0)
        self.assertEqual(update_data["deliveryCostPaise"], 0)
        self.assertEqual(update_data["totalAmount"], 0.0)
        self.assertEqual(update_data["totalAmountPaise"], 0)

    @patch("app.api.routes.customer.db")
    async def test_remove_item_from_order_recalculates_delivery(self, mock_db):
        """Deleting an item from the order recalculates delivery cost for remaining items."""
        item1 = DummyOrderItem(id="i1", orderId="ord-1", unitPrice=300.0, totalPrice=300.0, quantity=1, filamentGrams=500.0)
        item2 = DummyOrderItem(id="i2", orderId="ord-1", unitPrice=700.0, totalPrice=700.0, quantity=1, filamentGrams=2500.0)

        # Initial order: 3000g -> 288.0
        order = DummyOrder(
            id="ord-1",
            deliveryMethod="courier",
            deliveryCost=288.0,
            subtotal=1000.0,
            taxAmount=180.0,
            totalAmount=1468.0,
            items=[item1, item2],
            status="model_confirmed",
        )

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.orderitem.delete = AsyncMock()
        # After deleting item2, only item1 remains (500g -> 48.0)
        mock_db.orderitem.find_many = AsyncMock(return_value=[item1])
        mock_db.order.update = AsyncMock()

        result = await remove_item_from_order("ord-1", "i2", current_user=None)
        self.assertTrue(result["success"])

        mock_db.order.update.assert_called_once()
        update_data = mock_db.order.update.call_args[1]["data"]

        self.assertEqual(update_data["subtotal"], 300.0)
        self.assertEqual(update_data["subtotalPaise"], 30000)
        self.assertEqual(update_data["taxAmount"], 54.0)
        self.assertEqual(update_data["taxAmountPaise"], 5400)
        self.assertEqual(update_data["deliveryCost"], 48.0)
        self.assertEqual(update_data["deliveryCostPaise"], 4800)
        self.assertEqual(update_data["totalAmount"], 402.0)  # 300 + 54 + 48 = 402
        self.assertEqual(update_data["totalAmountPaise"], 40200)

    @patch("app.api.routes.quotes.db")
    async def test_sync_order_pricing_from_quotes_recalculates_delivery(self, mock_db):
        """_sync_order_pricing_from_quotes updates deliveryCost and deliveryCostPaise based on active lines."""
        ql_a = DummyQuoteLine(id="ql-a", calculatedPrice=300.0, quantity=1, filamentGrams=500.0, folderPath="/a")
        # Revised quote accepts only ql_a (ql_b was excluded)
        order = DummyOrder(
            id="ord-1",
            deliveryMethod="courier",
            deliveryCost=288.0,  # Old stale delivery fee from 3000g
            subtotal=1000.0,
            taxAmount=180.0,
            totalAmount=1468.0,
        )

        mock_db.order.find_unique = AsyncMock(return_value=order)
        mock_db.quotelineitem.find_many = AsyncMock(return_value=[ql_a])
        mock_db.order.update = AsyncMock()
        mock_db.orderitem.update = AsyncMock()

        await _sync_order_pricing_from_quotes("ord-1", new_status="quote_approved", accepted_lines=[ql_a])

        mock_db.order.update.assert_called_once()
        update_data = mock_db.order.update.call_args[1]["data"]

        self.assertEqual(update_data["subtotal"], 300.0)
        self.assertEqual(update_data["subtotalPaise"], 30000)
        self.assertEqual(update_data["taxAmount"], 54.0)
        self.assertEqual(update_data["taxAmountPaise"], 5400)
        self.assertEqual(update_data["deliveryCost"], 48.0)  # 500g -> 48.0 (not stale 288.0)
        self.assertEqual(update_data["deliveryCostPaise"], 4800)
        self.assertEqual(update_data["totalAmount"], 402.0)
        self.assertEqual(update_data["totalAmountPaise"], 40200)
        self.assertEqual(update_data["status"], "quote_approved")

    @patch("app.api.routes.customer.db")
    @patch("app.api.routes.quotes.db")
    async def test_customer_and_quote_routes_produce_identical_pricing(self, mock_quotes_db, mock_customer_db):
        """Both customer and quote paths calculate identical delivery, tax, and totals for the same part."""
        item = DummyOrderItem(id="i1", orderId="ord-1", unitPrice=600.0, totalPrice=1200.0, quantity=2, filamentGrams=800.0)
        ql = DummyQuoteLine(id="ql-1", calculatedPrice=600.0, quantity=2, filamentGrams=800.0)

        order_c = DummyOrder(id="ord-1", deliveryMethod="courier", deliveryCost=500.0, items=[item])
        order_q = DummyOrder(id="ord-1", deliveryMethod="courier", deliveryCost=500.0, items=[item])

        mock_customer_db.order.find_unique = AsyncMock(return_value=order_c)
        mock_customer_db.orderitem.update = AsyncMock()
        mock_customer_db.order.update = AsyncMock()
        mock_customer_db.activitylog.create = AsyncMock()
        mock_customer_db.orderitem.find_many = AsyncMock(return_value=[item])
        mock_customer_db.orderitem.find_unique = AsyncMock(return_value=item)

        mock_quotes_db.order.find_unique = AsyncMock(return_value=order_q)
        mock_quotes_db.order.update = AsyncMock()
        mock_quotes_db.orderitem.update = AsyncMock()

        # Customer route
        await update_order_item_review("ord-1", "i1", OrderItemReviewUpdate(unitPrice=600.0), current_user={"id": "u1", "role": "admin"})
        cust_update = mock_customer_db.order.update.call_args[1]["data"]

        # Quote route
        await _sync_order_pricing_from_quotes("ord-1", accepted_lines=[ql])
        quote_update = mock_quotes_db.order.update.call_args[1]["data"]

        # Both must produce identical financial figures
        self.assertEqual(cust_update["subtotal"], quote_update["subtotal"])
        self.assertEqual(cust_update["taxAmount"], quote_update["taxAmount"])
        self.assertEqual(cust_update["deliveryCost"], quote_update["deliveryCost"])
        self.assertEqual(cust_update["totalAmount"], quote_update["totalAmount"])
        self.assertEqual(cust_update["deliveryCostPaise"], quote_update["deliveryCostPaise"])
        self.assertEqual(cust_update["totalAmountPaise"], quote_update["totalAmountPaise"])


if __name__ == "__main__":
    unittest.main()
