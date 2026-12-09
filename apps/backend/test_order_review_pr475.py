import unittest
from unittest.mock import patch, AsyncMock, MagicMock
from types import SimpleNamespace
from datetime import datetime, timezone
from fastapi import HTTPException

from app.api.routes.customer import (
    ApproveQuoteBody,
    send_order_quote,
    approve_order_quote,
    recall_order_quote,
    is_unprintable,
    unprintable_note,
)
from prisma.enums import QuoteStatus, OrderStatus


class TestPR475OrderReviewFixes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.staff_user = {"id": "staff-1", "email": "staff@fracktal.in", "role": "admin"}
        self.customer_user = {"id": "cust-1", "email": "customer@example.com", "role": "customer"}

    # ──────────────────────────────────────────────────────────────────────────
    # Requirement 1 & Pavan's A & E: Duplicate active quotes and decided lines
    # ──────────────────────────────────────────────────────────────────────────

    async def test_send_quote_cancels_earlier_active_lines_and_creates_new_line(self):
        """Pavan A & E: Quote sent from Quote Builder, then sent from order page.
        Older sent/viewed line is cancelled, a new quote line is created with the new price,
        and approval only accepts the active quote line without double-counting.
        """
        # Order with 1 item (unitPrice=500, total=500)
        item = SimpleNamespace(
            id="item-1",
            orderId="ord-1",
            quantity=1,
            unitPrice=500.0,
            totalPrice=500.0,
            fileName="bracket.stl",
            folderPath="uploads/bracket.stl",
            color="black",
            quoteLineId="ql-builder-1",
        )
        order = SimpleNamespace(
            id="ord-1",
            orderNumber="ORD-100",
            status="placed",
            userId="cust-1",
            customerId="cust-1",
            customer=SimpleNamespace(email="customer@example.com", name="Customer"),
            items=[item],
            totalAmount=590.0,
            subtotal=500.0,
        )

        # Existing quote line from Quote Builder (already sent earlier at old price 400.0)
        existing_builder_line = SimpleNamespace(
            id="ql-builder-1",
            orderId="ord-1",
            status="sent",
            calculatedPrice=400.0,
            configJson={"layerHeight": 0.2, "infill": 30},
        )

        # New quote line created by send_order_quote at reviewed price 500.0
        new_line = SimpleNamespace(
            id="ql-orderpage-2",
            orderId="ord-1",
            status="sent",
            calculatedPrice=500.0,
            configJson={"layerHeight": 0.2, "infill": 30, "priceSource": "manual"},
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)

        tx_mock = MagicMock()
        tx_mock.__aenter__ = AsyncMock(return_value=tx_mock)
        tx_mock.__aexit__ = AsyncMock(return_value=None)
        tx_mock.quotelineitem = MagicMock()
        tx_mock.quotelineitem.update_many = AsyncMock()
        tx_mock.quotelineitem.find_unique = AsyncMock(return_value=existing_builder_line)
        tx_mock.quotelineitem.create = AsyncMock(return_value=new_line)
        tx_mock.orderitem = MagicMock()
        tx_mock.orderitem.update = AsyncMock()
        tx_mock.activitylog = MagicMock()
        tx_mock.activitylog.create = AsyncMock()
        db_mock.tx = MagicMock(return_value=tx_mock)

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.services.email.send_email_async", AsyncMock()), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("s@fracktal.in", "Support", "s@fracktal.in"))):

            res = await send_order_quote(order_id="ord-1", current_user=self.staff_user)
            self.assertTrue(res["success"])

            # 1. Previous active lines (draft/sent/viewed) must be cancelled
            tx_mock.quotelineitem.update_many.assert_called_once()
            cancel_args = tx_mock.quotelineitem.update_many.call_args[1]
            self.assertEqual(cancel_args["where"]["orderId"], "ord-1")
            self.assertIn("sent", cancel_args["where"]["status"]["in"])
            self.assertIn("viewed", cancel_args["where"]["status"]["in"])
            self.assertEqual(cancel_args["data"]["status"], QuoteStatus.cancelled)

            # 2. A new quote line is created instead of updating in place
            tx_mock.quotelineitem.create.assert_called_once()
            create_data = tx_mock.quotelineitem.create.call_args[1]["data"]
            self.assertEqual(create_data["calculatedPrice"], 500.0)
            self.assertEqual(create_data["status"], QuoteStatus.sent)
            # Preserved config from builder line
            self.assertEqual(create_data["configJson"].data["layerHeight"], 0.2)
            self.assertEqual(create_data["configJson"].data["infill"], 30)

            # 3. OrderItem is updated to link to the new quote line
            tx_mock.orderitem.update.assert_called_once_with(
                where={"id": "item-1"},
                data={"quoteLineId": "ql-orderpage-2"}
            )

        # Now test customer approves: item points to ql-orderpage-2
        item.quoteLineId = "ql-orderpage-2"
        # In DB, the builder line is now cancelled, but even if both were returned in find_many:
        db_mock.order.find_unique = AsyncMock(return_value=order)
        # find_many returns active sent lines
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[new_line])
        db_mock.activitylog.create = AsyncMock()

        tx_approve_mock = MagicMock()
        tx_approve_mock.__aenter__ = AsyncMock(return_value=tx_approve_mock)
        tx_approve_mock.__aexit__ = AsyncMock(return_value=None)
        tx_approve_mock.quotelineitem = MagicMock()
        tx_approve_mock.quotelineitem.update_many = AsyncMock(return_value=1)
        tx_approve_mock.order.update_many = AsyncMock(return_value=1)
        tx_approve_mock.activitylog.create = AsyncMock()
        db_mock.tx = MagicMock(return_value=tx_approve_mock)

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", new_callable=AsyncMock) as mock_sync:
            approve_res = await approve_order_quote(order_id="ord-1", current_user=self.customer_user)
            self.assertTrue(approve_res["success"])
            self.assertEqual(approve_res["status"], "quote_approved")

            # Only new_line (500.0) was accepted
            # Accepted only if its status is still the one read (#488/#487).
            tx_approve_mock.quotelineitem.update_many.assert_called_once_with(
                where={"id": "ql-orderpage-2", "status": new_line.status},
                data={"status": QuoteStatus.accepted, "statusActorId": "cust-1", "statusUpdatedAt": unittest.mock.ANY}
            )
            # Sync pricing is called with the accepted line, NOT double-counting
            mock_sync.assert_awaited_once_with("ord-1", new_status="quote_approved", accepted_lines=[new_line], client=tx_approve_mock)

    async def test_send_quote_preserves_decided_quote_lines(self):
        """Pavan E: send_order_quote must not overwrite or mutate quote lines that were already
        accepted or rejected by the customer. It creates a new line and leaves decided lines intact.
        """
        item = SimpleNamespace(
            id="item-decided",
            orderId="ord-decided",
            quantity=1,
            unitPrice=750.0,
            totalPrice=750.0,
            fileName="part.stl",
            folderPath="uploads/part.stl",
            color="black",
            quoteLineId="ql-accepted-historical",
        )
        order = SimpleNamespace(
            id="ord-decided",
            orderNumber="ORD-DECIDED",
            status="placed",
            userId="cust-1",
            customerId="cust-1",
            customer=SimpleNamespace(email="customer@example.com", name="Customer"),
            items=[item],
            totalAmount=885.0,
            subtotal=750.0,
        )
        # Historical line that customer previously accepted or rejected
        historical_line = SimpleNamespace(
            id="ql-accepted-historical",
            orderId="ord-decided",
            status="accepted",
            calculatedPrice=600.0,
            configJson={"layerHeight": 0.28},
        )
        new_revised_line = SimpleNamespace(
            id="ql-revised-new",
            orderId="ord-decided",
            status="sent",
            calculatedPrice=750.0,
            configJson={"layerHeight": 0.28, "priceSource": "manual"},
        )

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)

        tx_mock = MagicMock()
        tx_mock.__aenter__ = AsyncMock(return_value=tx_mock)
        tx_mock.__aexit__ = AsyncMock(return_value=None)
        tx_mock.quotelineitem = MagicMock()
        tx_mock.quotelineitem.update_many = AsyncMock()
        tx_mock.quotelineitem.find_unique = AsyncMock(return_value=historical_line)
        tx_mock.quotelineitem.create = AsyncMock(return_value=new_revised_line)
        tx_mock.orderitem = MagicMock()
        tx_mock.orderitem.update = AsyncMock()
        tx_mock.activitylog = MagicMock()
        tx_mock.activitylog.create = AsyncMock()
        db_mock.tx = MagicMock(return_value=tx_mock)

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.services.email.send_email_async", AsyncMock()), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("s@fracktal.in", "Support", "s@fracktal.in"))):

            res = await send_order_quote(order_id="ord-decided", current_user=self.staff_user)
            self.assertTrue(res["success"])

            # update_many only cancelled draft/sent/viewed, NEVER accepted/rejected
            cancel_where = tx_mock.quotelineitem.update_many.call_args[1]["where"]
            self.assertNotIn("accepted", cancel_where["status"]["in"])
            self.assertNotIn("rejected", cancel_where["status"]["in"])

            # Created brand new line
            tx_mock.quotelineitem.create.assert_called_once()
            created_line_data = tx_mock.quotelineitem.create.call_args[1]["data"]
            self.assertEqual(created_line_data["calculatedPrice"], 750.0)
            self.assertEqual(created_line_data["configJson"].data["layerHeight"], 0.28)

            # OrderItem point to the new line
            tx_mock.orderitem.update.assert_called_once_with(
                where={"id": "item-decided"},
                data={"quoteLineId": "ql-revised-new"}
            )

    # ──────────────────────────────────────────────────────────────────────────
    # Requirement 2 & Pavan's D: Reject quote sends for orders in invalid status
    # ──────────────────────────────────────────────────────────────────────────

    async def test_send_quote_rejects_paid_or_terminal_orders(self):
        """Pavan D: send_order_quote must refuse (409) if the order is already paid,
        in_production, confirmed, cancelled, delivered, or refunded.
        It must leave order and quote lines unchanged and send no emails.
        """
        for invalid_status in ("paid", "in_production", "confirmed", "cancelled", "delivered", "refunded", "quote_approved"):
            item = SimpleNamespace(
                id="item-x",
                orderId="ord-invalid",
                quantity=1,
                unitPrice=500.0,
                totalPrice=500.0,
                fileName="test.stl",
            )
            order = SimpleNamespace(
                id="ord-invalid",
                orderNumber="ORD-INVALID",
                status=invalid_status,
                items=[item],
                totalAmount=590.0,
            )

            db_mock = MagicMock()
            db_mock.order.find_unique = AsyncMock(return_value=order)
            db_mock.tx = MagicMock()

            mock_send_email = AsyncMock()

            with patch("app.api.routes.customer.db", db_mock), \
                 patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=(invalid_status == "paid"))), \
                 patch("app.services.email.send_email_async", mock_send_email):

                with self.assertRaises(HTTPException) as ctx:
                    await send_order_quote(order_id="ord-invalid", current_user=self.staff_user)

                self.assertEqual(ctx.exception.status_code, 409)
                self.assertIn("is not awaiting review", ctx.exception.detail)
                # Tx must not have been entered, no quote line created/cancelled, no email sent
                db_mock.tx.assert_not_called()
                mock_send_email.assert_not_called()

    async def test_send_quote_rejects_order_with_succeeded_payment(self):
        """Pavan D: Even if order.status is 'placed', a paid order (paidAt set,
        #503) gets 409 Conflict from send_order_quote.
        """
        from datetime import datetime, timezone
        item = SimpleNamespace(id="item-y", orderId="ord-pd", quantity=1, unitPrice=500.0, totalPrice=500.0, fileName="part.stl")
        order = SimpleNamespace(id="ord-pd", orderNumber="ORD-PD", status="placed", items=[item], totalAmount=590.0,
                                paidAt=datetime(2026, 12, 4, tzinfo=timezone.utc))

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
        db_mock.payment.find_many = AsyncMock(return_value=[])
        db_mock.tx = MagicMock()

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=True)):

            with self.assertRaises(HTTPException) as ctx:
                await send_order_quote(order_id="ord-pd", current_user=self.staff_user)

            self.assertEqual(ctx.exception.status_code, 409)
            db_mock.tx.assert_not_called()

    # ──────────────────────────────────────────────────────────────────────────
    # Requirement 3 & Pavan's B: Prevent quote recall during pending payment
    # ──────────────────────────────────────────────────────────────────────────

    async def test_recall_quote_refuses_when_payment_is_pending(self):
        """Pavan B: recall_order_quote returns 409 Conflict when a pending payment row exists."""
        order = SimpleNamespace(id="ord-recall", orderNumber="ORD-REC", status="quote_approved")
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
        db_mock.payment.find_many = AsyncMock(return_value=[])
        db_mock.tx = MagicMock()

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.has_pending_payment", AsyncMock(return_value=True)):

            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="ord-recall", current_user=self.staff_user)

            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("payment is currently pending", ctx.exception.detail)
            db_mock.tx.assert_not_called()

    async def test_recall_quote_refuses_while_a_checkout_is_in_flight(self):
        """Pavan B: recall returns 409 while the customer's checkout is live.
        An abandoned one (older than PENDING_PAYMENT_TTL_MINUTES) no longer
        blocks it (#481, test_recall_payment_race.py)."""
        order = SimpleNamespace(id="ord-recall-2", orderNumber="ORD-REC-2", status="pending_payment")
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
        db_mock.payment.find_many = AsyncMock(return_value=[])
        db_mock.tx = MagicMock()

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.has_pending_payment", AsyncMock(return_value=True)):

            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="ord-recall-2", current_user=self.staff_user)

            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("payment is currently pending", ctx.exception.detail)
            db_mock.tx.assert_not_called()

    # ──────────────────────────────────────────────────────────────────────────
    # Requirement 4 & Pavan's C: Represent cannot-print as structured data
    # ──────────────────────────────────────────────────────────────────────────

    def test_structured_cannot_print_identification(self):
        """is_unprintable reads the one structured marker an OrderItem has,
        reviewReason == "cannot_print" (what update_order_item_review writes),
        on a model or on the dict the API builds from it. Free text never counts.
        """
        self.assertTrue(is_unprintable(SimpleNamespace(reviewReason="cannot_print")))
        self.assertTrue(is_unprintable({"reviewReason": "cannot_print"}))

        # General review reasons and notes must NOT be detected as unprintable
        self.assertFalse(is_unprintable(SimpleNamespace(reviewReason="Needs a manual review")))
        self.assertFalse(is_unprintable(SimpleNamespace(reviewReason="Cannot be printed: thin walls")))
        self.assertFalse(is_unprintable(SimpleNamespace(operatorNotes="Wall thickness 1.2mm looks ok")))
        self.assertFalse(is_unprintable({"reviewReason": "Custom color check"}))
        self.assertFalse(is_unprintable(None))

    def test_unprintable_note_preserves_engineer_feedback(self):
        """Pavan C: unprintable_note extracts clean engineer feedback from operatorNotes or notes."""
        item1 = SimpleNamespace(operatorNotes="Wall thickness is 0.3mm (minimum 0.8mm required)")
        self.assertEqual(unprintable_note(item1), "Wall thickness is 0.3mm (minimum 0.8mm required)")

        item2 = SimpleNamespace(note="Non-manifold mesh with 14 self-intersections")
        self.assertEqual(unprintable_note(item2), "Non-manifold mesh with 14 self-intersections")

        item3 = SimpleNamespace(reviewReason="cannot_print")
        self.assertEqual(unprintable_note(item3), "Did not meet manufacturing specifications.")

    # ──────────────────────────────────────────────────────────────────────────
    # Issue #487: Staff "Mark Approved (Customer Agreed)" before quote is sent
    # ──────────────────────────────────────────────────────────────────────────

    async def test_staff_mark_approved_without_sent_quote_succeeds_and_sends_no_email(self):
        """Issue #487: Staff can approve a priced order without a prior sent/viewed quote line.
        Creates accepted QuoteLineItems with sentAt=None, updates order to quote_approved,
        records offlineApproval in activity log, and sends NO customer quote email.
        """
        item = SimpleNamespace(
            id="item-487",
            orderId="ord-487",
            quantity=2,
            unitPrice=250.0,
            totalPrice=500.0,
            fileName="bracket.stl",
            folderPath="uploads/bracket.stl",
            color="black",
            quoteLineId=None,
        )
        order = SimpleNamespace(
            id="ord-487",
            orderNumber="FW-487",
            status="placed",
            userId="cust-1",
            customerId="cust-1",
            customer=SimpleNamespace(id="cust-1", email="customer@example.com", name="Customer"),
            items=[item],
            subtotal=500.0,
            totalAmount=590.0,
        )
        created_line = SimpleNamespace(id="ql-offline-1", status="accepted", calculatedPrice=250.0, quantity=2)

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])

        tx_mock = MagicMock()
        tx_mock.__aenter__ = AsyncMock(return_value=tx_mock)
        tx_mock.__aexit__ = AsyncMock(return_value=None)
        tx_mock.quotelineitem = MagicMock()
        tx_mock.quotelineitem.update_many = AsyncMock()
        tx_mock.quotelineitem.create = AsyncMock(return_value=created_line)
        tx_mock.orderitem = MagicMock()
        tx_mock.orderitem.update = AsyncMock()
        tx_mock.activitylog = MagicMock()
        tx_mock.activitylog.create = AsyncMock()
        tx_mock.order.update_many = AsyncMock(return_value=1)  # the conditional claim
        db_mock.tx = MagicMock(return_value=tx_mock)

        mock_send_email = AsyncMock()
        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", new_callable=AsyncMock) as mock_sync, \
             patch("app.services.email.send_email_async", mock_send_email):

            res = await approve_order_quote(
                order_id="ord-487", body=ApproveQuoteBody(agreedVia="phone", note="Call with buyer"),
                current_user=self.staff_user,
            )

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], "quote_approved")
        tx_mock.quotelineitem.create.assert_awaited_once()
        create_data = tx_mock.quotelineitem.create.call_args[1]["data"]
        self.assertEqual(create_data["status"], QuoteStatus.accepted)
        self.assertIsNone(create_data["sentAt"])
        self.assertTrue(create_data["configJson"].data["approvedOffline"])
        tx_mock.orderitem.update.assert_awaited_once_with(
            where={"id": "item-487"},
            data={"quoteLineId": "ql-offline-1"},
        )
        tx_mock.activitylog.create.assert_awaited_once()
        log_details = tx_mock.activitylog.create.call_args[1]["data"]["details"].data
        self.assertTrue(log_details["offlineApproval"])
        self.assertEqual(log_details["agreedVia"], "phone")
        self.assertEqual(log_details["note"], "Call with buyer")
        # The order is re-priced inside the same transaction.
        mock_sync.assert_awaited_once_with("ord-487", new_status="quote_approved", accepted_lines=[created_line], client=tx_mock)
        mock_send_email.assert_not_called()

    def _priced_placed_order(self, order_id="ord-487b"):
        item = SimpleNamespace(
            id="item-b", orderId=order_id, quantity=1, unitPrice=300.0, totalPrice=300.0,
            fileName="clip.stl", folderPath="uploads/clip.stl", color="black", quoteLineId=None,
            reviewReason=None, operatorNotes=None,
        )
        return SimpleNamespace(
            id=order_id, orderNumber="FW-487B", status="placed", userId="cust-1", customerId="cust-1",
            customer=None, items=[item], subtotal=300.0, totalAmount=354.0,
        )

    async def test_staff_mark_approved_needs_to_say_how_the_customer_agreed(self):
        """#487: staff approving for the customer must record how they agreed;
        "other" also needs a note. Nothing is written otherwise."""
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self._priced_placed_order())
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])
        db_mock.tx = MagicMock()
        with patch("app.api.routes.customer.db", db_mock):
            for body in (None, ApproveQuoteBody(), ApproveQuoteBody(agreedVia="other")):
                with self.assertRaises(HTTPException) as ctx:
                    await approve_order_quote(order_id="ord-487b", body=body, current_user=self.staff_user)
                self.assertEqual(ctx.exception.status_code, 400)
        db_mock.tx.assert_not_called()

    async def test_staff_mark_approved_twice_at_once_writes_once(self):
        """#487: the order is claimed with a conditional status update first; if
        another approval already moved it, this one is a 409 and creates nothing."""
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=self._priced_placed_order())
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])
        tx_mock = MagicMock()
        tx_mock.__aenter__ = AsyncMock(return_value=tx_mock)
        tx_mock.__aexit__ = AsyncMock(return_value=None)
        tx_mock.order.update_many = AsyncMock(return_value=0)  # someone else got there first
        tx_mock.quotelineitem.create = AsyncMock()
        tx_mock.activitylog.create = AsyncMock()
        db_mock.tx = MagicMock(return_value=tx_mock)
        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", new_callable=AsyncMock) as mock_sync:
            with self.assertRaises(HTTPException) as ctx:
                await approve_order_quote(
                    order_id="ord-487b", body=ApproveQuoteBody(agreedVia="email"), current_user=self.staff_user,
                )
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(tx_mock.order.update_many.await_args.kwargs["where"], {"id": "ord-487b", "status": "placed"})
        tx_mock.quotelineitem.create.assert_not_called()
        tx_mock.activitylog.create.assert_not_called()
        mock_sync.assert_not_awaited()

    async def test_staff_mark_approved_retry_is_idempotent(self):
        """Issue #487: Retrying approve_order_quote on an already quote_approved order is a safe no-op."""
        order = SimpleNamespace(
            id="ord-487-retry",
            orderNumber="FW-487-R",
            status="quote_approved",
            userId="cust-1",
            items=[],
        )
    async def test_update_order_item_review_and_get_order_expose_cannot_print_boolean(self):
        from app.api.routes.customer import OrderItemReviewUpdate, get_order, update_order_item_review

        item = MagicMock()
        item.id = "item-cp-1"
        item.orderId = "ord-cp-1"
        item.quantity = 1
        item.fileName = "thin.stl"
        item.unitPrice = 0.0
        item.totalPrice = 0.0
        item.reviewReason = "cannot_print"
        item.operatorNotes = "Wall 0.4mm"
        item.model_dump = MagicMock(return_value={
            "id": "item-cp-1",
            "orderId": "ord-cp-1",
            "quantity": 1,
            "fileName": "thin.stl",
            "unitPrice": 0.0,
            "totalPrice": 0.0,
            "reviewReason": "cannot_print",
            "operatorNotes": "Wall 0.4mm",
        })

        order = MagicMock()
        order.id = "ord-cp-1"
        order.orderNumber = "FW-CP-1"
        order.projectName = "ThinPart"
        order.userId = "cust-1"
        order.status = "placed"
        order.subtotal = 0.0
        order.taxAmount = 0.0
        order.totalAmount = 0.0
        order.deliveryCost = 0.0
        order.reviewBeforePayment = True
        order.sentToProductionAt = None
        order.items = [item]
        order.quoteLineItems = []
        order.paidAt = None  # paid means paidAt (#503)
        order.model_dump = MagicMock(return_value={
            "id": "ord-cp-1",
            "orderNumber": "FW-CP-1",
            "status": "placed",
            "items": [item.model_dump()],
            "quoteLineItems": [],
        })

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
        db_mock.orderitem.find_unique = AsyncMock(return_value=item)
        db_mock.orderitem.find_many = AsyncMock(return_value=[item])
        db_mock.orderitem.update = AsyncMock(return_value=item)
        db_mock.order.update = AsyncMock(return_value=order)
        db_mock.activitylog.create = AsyncMock()
        db_mock.activitylog.find_first = AsyncMock(return_value=None)
        db_mock.activitylog.find_many = AsyncMock(return_value=[])

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer._latest_payment_record", AsyncMock(return_value=None)):
            res = await update_order_item_review(
                order_id="ord-cp-1",
                item_id="item-cp-1",
                body=OrderItemReviewUpdate(cannotPrint=True, note="Wall 0.4mm"),
                current_user=self.staff_user,
            )
            self.assertIs(res["item"]["cannotPrint"], True)

            fetched = await get_order("ord-cp-1", current_user=self.staff_user)
            self.assertIs(fetched["items"][0]["cannotPrint"], True)

    async def test_recall_quote_raises_error_when_payment_check_fails(self):
        order = SimpleNamespace(id="ord-err", orderNumber="FW-ERR-1", status="quote_approved", quoteLineItems=[])
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
        db_mock.payment.find_many = AsyncMock(return_value=[])
        db_mock.tx = MagicMock()

        with patch("app.api.routes.customer.db", db_mock):
            res = await approve_order_quote(order_id="ord-487-retry", current_user=self.staff_user)

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], "quote_approved")
        db_mock.tx.assert_not_called()

    async def test_staff_mark_approved_rejects_unpriced_or_empty_order_without_partial_records(self):
        """Issue #487: Unpriced or empty orders fail with 400 and leave no quote/activity records."""
        empty_order = SimpleNamespace(
            id="ord-empty",
            orderNumber="FW-EMPTY",
            status="placed",
            userId="cust-1",
            items=[],
        )
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=empty_order)
        db_mock.quotelineitem.find_many = AsyncMock(return_value=[])
        db_mock.tx = MagicMock()

        with patch("app.api.routes.customer.db", db_mock):
            with self.assertRaises(HTTPException) as ctx:
                await approve_order_quote(order_id="ord-empty", current_user=self.staff_user)
            self.assertEqual(ctx.exception.status_code, 400)
            db_mock.tx.assert_not_called()

        unpriced_item = SimpleNamespace(
            id="item-unp", orderId="ord-unp", quantity=1, unitPrice=0.0, totalPrice=0.0, fileName="part.stl"
        )
        unpriced_order = SimpleNamespace(
            id="ord-unp", orderNumber="FW-UNP", status="placed", userId="cust-1", items=[unpriced_item], subtotal=0.0, totalAmount=0.0
        )
        db_mock.order.find_unique = AsyncMock(return_value=unpriced_order)
        with patch("app.api.routes.customer.db", db_mock):
            with self.assertRaises(HTTPException) as ctx2:
                await approve_order_quote(order_id="ord-unp", current_user=self.staff_user)
            self.assertEqual(ctx2.exception.status_code, 400)
            db_mock.tx.assert_not_called()
        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(side_effect=RuntimeError("db down"))):
            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="ord-err", current_user=self.staff_user)
            self.assertEqual(ctx.exception.status_code, 500)
            db_mock.tx.assert_not_called()

    async def test_recall_quote_aborts_if_payment_claims_order_concurrently(self):
        order = SimpleNamespace(id="ord-race", orderNumber="FW-RACE", status="quote_approved", quoteLineItems=[])
        tx = MagicMock()
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(return_value=order)
        tx.order.update_many = AsyncMock(return_value=0)
        tx.payment.find_first = AsyncMock(return_value=None)
        tx.quotelineitem.update_many = AsyncMock(return_value=1)
        tx.activitylog.create = AsyncMock()

        class _TxCtx:
            async def __aenter__(self_inner):
                return tx
            async def __aexit__(self_inner, exc_type, exc, tb):
                return False

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
        db_mock.payment.find_many = AsyncMock(return_value=[])
        db_mock.tx = MagicMock(return_value=_TxCtx())

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.has_pending_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.expire_stale_pending_payments", AsyncMock(return_value=0)):
            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="ord-race", current_user=self.staff_user)
            self.assertEqual(ctx.exception.status_code, 409)
            tx.activitylog.create.assert_not_awaited()

    async def test_approve_recall_resend_approve_updates_final_order_total(self):
        from app.api.routes.customer import approve_order_quote, recall_order_quote, send_order_quote

        state = {
            "order_status": "placed",
            "subtotal": 1000.0,
            "taxAmount": 180.0,
            "deliveryCost": 40.0,
            "totalAmount": 1220.0,
            "quotes": [],
            "items": [
                SimpleNamespace(
                    id="it-1", orderId="ord-loop", fileId="f-1", fileName="part.stl",
                    folderPath="orders/part.stl", quoteLineId=None,
                    quantity=1, unitPrice=1000.0, totalPrice=1000.0,
                    materialName="PLA", color="Black", processName="FDM",
                    infillLabel="20%", precisionLabel="0.2mm",
                    reviewReason=None, operatorNotes=None,
                )
            ],
        }

        def make_order_obj():
            return SimpleNamespace(
                id="ord-loop",
                orderNumber="FW-LOOP-1",
                status=state["order_status"],
                subtotal=state["subtotal"],
                taxAmount=state["taxAmount"],
                deliveryCost=state["deliveryCost"],
                deliveryMethod="standard",
                totalAmount=state["totalAmount"],
                reviewBeforePayment=True,
                userId="cust-1",
                customerId="c-1",
                customer=SimpleNamespace(id="c-1", name="Cust", email="cust@example.com", phone="999"),
                contactEmail="cust@example.com",
                billingName="Cust",
                items=state["items"],
                quoteLineItems=state["quotes"],
            )

        async def _find_order(where=None, include=None):
            return make_order_obj()

        async def _update_order(where=None, data=None):
            for k, v in (data or {}).items():
                if k == "status":
                    state["order_status"] = str(v.value if hasattr(v, "value") else v)
                elif k in state:
                    state[k] = v
            return make_order_obj()

        async def _update_order_many(where=None, data=None):
            expected = (where or {}).get("status")
            if expected and state["order_status"] != expected:
                return 0
            await _update_order(where=where, data=data)
            return 1

        async def _create_ql(data=None):
            ql = SimpleNamespace(
                id=f"ql-{len(state['quotes']) + 1}",
                status=str(data.get("status", "sent").value if hasattr(data.get("status"), "value") else data.get("status", "sent")),
                calculatedPrice=data.get("calculatedPrice", data.get("unitPrice", 0.0)),
                unitPrice=data.get("unitPrice", 0.0),
                totalPrice=data.get("totalPrice", 0.0),
                quantity=data.get("quantity", 1),
                fileId=data.get("fileId"),
                fileName=data.get("fileName"),
                folderPath=data.get("folderPath"),
                slicerJson=None,
                statusActorId=data.get("statusActorId"),
                sentAt=data.get("sentAt"),
            )
            state["quotes"].append(ql)
            return ql

        async def _update_ql_many(where=None, data=None):
            st = (where or {}).get("status", {})
            if isinstance(st, dict):
                statuses = [str(s.value if hasattr(s, "value") else s) for s in st.get("in", [])]
            else:
                statuses = [str(st.value if hasattr(st, "value") else st)]
            if (where or {}).get("id"):
                wanted = where["id"]
                count = 0
                for q in state["quotes"]:
                    if q.id == wanted and (not statuses or q.status in statuses):
                        q.status = str(data.get("status").value if hasattr(data.get("status"), "value") else data.get("status"))
                        count += 1
                return count
            new_st = str(data.get("status").value if hasattr(data.get("status"), "value") else data.get("status"))
            count = 0
            for q in state["quotes"]:
                if not statuses or q.status in statuses:
                    q.status = new_st
                    count += 1
            return count

        async def _find_ql_many(where=None):
            statuses = [str(s.value if hasattr(s, "value") else s) for s in (where or {}).get("status", {}).get("in", [])]
            return [q for q in state["quotes"] if not statuses or q.status in statuses]

        async def _update_ql(where=None, data=None):
            qid = (where or {}).get("id")
            for q in state["quotes"]:
                if q.id == qid:
                    for k, v in (data or {}).items():
                        setattr(q, k, str(v.value if hasattr(v, "value") else v))
                    return q
            return None

        tx = MagicMock()
        tx.query_raw = AsyncMock(return_value=[])
        tx.order.find_unique = AsyncMock(side_effect=_find_order)
        tx.order.update = AsyncMock(side_effect=_update_order)
        tx.order.update_many = AsyncMock(side_effect=_update_order_many)
        tx.quotelineitem.create = AsyncMock(side_effect=_create_ql)
        tx.quotelineitem.update = AsyncMock(side_effect=_update_ql)
        tx.quotelineitem.update_many = AsyncMock(side_effect=_update_ql_many)
        tx.quotelineitem.find_many = AsyncMock(side_effect=_find_ql_many)
        tx.orderitem.update = AsyncMock()
        tx.activitylog.create = AsyncMock()

        class _TxCtx:
            async def __aenter__(self_inner):
                return tx
            async def __aexit__(self_inner, exc_type, exc, tb):
                return False

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(side_effect=_find_order)
        db_mock.order.update = AsyncMock(side_effect=_update_order)
        db_mock.orderitem.update = AsyncMock()
        db_mock.activitylog.create = AsyncMock()
        db_mock.quotelineitem.find_many = AsyncMock(side_effect=_find_ql_many)
        db_mock.payment.find_first = AsyncMock(return_value=None)
        db_mock.payment.find_many = AsyncMock(return_value=[])
        db_mock.tx = MagicMock(return_value=_TxCtx())

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.quotes.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.has_pending_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.expire_stale_pending_payments", AsyncMock(return_value=0)), \
             patch("app.services.email.send_email_async", AsyncMock(return_value=True)):
            # 1. Send initial quote & customer approves. The part has no weight,
            #    so delivery is the Rs 40 minimum (#480): 1000 + 40 + 180 = 1220.
            await send_order_quote("ord-loop", current_user=self.staff_user)
            await approve_order_quote("ord-loop", current_user={"id": "cust-1", "role": "customer"})
            self.assertEqual(state["order_status"], "quote_approved")
            self.assertAlmostEqual(state["totalAmount"], 1220.0)

            # 2. Staff recalls quote -> back to placed, old quote lines cancelled
            await recall_order_quote("ord-loop", current_user=self.staff_user)
            self.assertEqual(state["order_status"], "placed")

            # 3. Staff revises item price to 1500, resends quote, and customer approves again
            state["items"][0].unitPrice = 1500.0
            state["items"][0].totalPrice = 1500.0
            await send_order_quote("ord-loop", current_user=self.staff_user)
            res = await approve_order_quote("ord-loop", current_user={"id": "cust-1", "role": "customer"})

            self.assertEqual(state["order_status"], "quote_approved")
            # 1500 + 40 delivery + 270 GST (18% of 1500) = 1810.0
            self.assertAlmostEqual(state["subtotal"], 1500.0)
            self.assertAlmostEqual(state["taxAmount"], 270.0)
            self.assertAlmostEqual(state["totalAmount"], 1810.0)
            self.assertTrue(res["success"])
            self.assertEqual(res["status"], "quote_approved")


if __name__ == "__main__":
    unittest.main()
