import unittest
from unittest.mock import patch, AsyncMock, MagicMock
from types import SimpleNamespace
from datetime import datetime, timezone
from fastapi import HTTPException

from app.api.routes.customer import (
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
        tx_approve_mock.quotelineitem.update = AsyncMock()
        db_mock.tx = MagicMock(return_value=tx_approve_mock)

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", new_callable=AsyncMock) as mock_sync:
            approve_res = await approve_order_quote(order_id="ord-1", current_user=self.customer_user)
            self.assertTrue(approve_res["success"])
            self.assertEqual(approve_res["status"], "quote_approved")

            # Only new_line (500.0) was accepted
            tx_approve_mock.quotelineitem.update.assert_called_once_with(
                where={"id": "ql-orderpage-2"},
                data={"status": QuoteStatus.accepted, "statusActorId": "cust-1", "statusUpdatedAt": unittest.mock.ANY}
            )
            # Sync pricing is called with the accepted line, NOT double-counting
            mock_sync.assert_awaited_once_with("ord-1", new_status="quote_approved", accepted_lines=[new_line])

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
        """Pavan D: Even if order.status is 'placed', if a succeeded payment exists,
        send_order_quote returns 409 Conflict.
        """
        item = SimpleNamespace(id="item-y", orderId="ord-pd", quantity=1, unitPrice=500.0, totalPrice=500.0, fileName="part.stl")
        order = SimpleNamespace(id="ord-pd", orderNumber="ORD-PD", status="placed", items=[item], totalAmount=590.0)

        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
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
        db_mock.tx = MagicMock()

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.has_pending_payment", AsyncMock(return_value=True)):

            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="ord-recall", current_user=self.staff_user)

            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("payment is currently pending", ctx.exception.detail)
            db_mock.tx.assert_not_called()

    async def test_recall_quote_refuses_when_order_status_is_pending_payment(self):
        """Pavan B: recall_order_quote returns 409 Conflict when order.status is pending_payment."""
        order = SimpleNamespace(id="ord-recall-2", orderNumber="ORD-REC-2", status="pending_payment")
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
        db_mock.tx = MagicMock()

        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.customer.has_succeeded_payment", AsyncMock(return_value=False)), \
             patch("app.api.routes.customer.has_pending_payment", AsyncMock(return_value=False)):

            with self.assertRaises(HTTPException) as ctx:
                await recall_order_quote(order_id="ord-recall-2", current_user=self.staff_user)

            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn("payment is currently pending", ctx.exception.detail)
            db_mock.tx.assert_not_called()

    # ──────────────────────────────────────────────────────────────────────────
    # Requirement 4 & Pavan's C: Represent cannot-print as structured data
    # ──────────────────────────────────────────────────────────────────────────

    def test_structured_cannot_print_identification(self):
        """Pavan C: is_unprintable checks structured fields (cannotPrint=True, reasonCode='cannot_print'),
        never matching arbitrary free-text comments.
        """
        # Structured flag
        self.assertTrue(is_unprintable(SimpleNamespace(cannotPrint=True)))
        self.assertTrue(is_unprintable({"cannotPrint": True}))

        # Reason code
        self.assertTrue(is_unprintable(SimpleNamespace(reasonCode="cannot_print")))
        self.assertTrue(is_unprintable(SimpleNamespace(reviewCode="cannot_print")))
        self.assertTrue(is_unprintable(SimpleNamespace(reviewReason="cannot_print")))
        self.assertTrue(is_unprintable({"reasonCode": "cannot_print"}))
        self.assertTrue(is_unprintable({"reviewReason": "cannot_print"}))

        # Explicit unprintable code
        self.assertTrue(is_unprintable(SimpleNamespace(reasonCode="unprintable")))
        self.assertTrue(is_unprintable(SimpleNamespace(reviewReason="unprintable")))

        # General review reasons must NOT be detected as unprintable
        self.assertFalse(is_unprintable(SimpleNamespace(reviewReason="Needs a manual review")))
        self.assertFalse(is_unprintable(SimpleNamespace(reviewReason="Pending engineer assessment")))
        self.assertFalse(is_unprintable(SimpleNamespace(operatorNotes="Wall thickness 1.2mm looks ok")))
        self.assertFalse(is_unprintable(SimpleNamespace(cannotPrint=False, reviewReason="Custom color check")))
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
        db_mock.tx = MagicMock(return_value=tx_mock)

        mock_send_email = AsyncMock()
        with patch("app.api.routes.customer.db", db_mock), \
             patch("app.api.routes.quotes._sync_order_pricing_from_quotes", new_callable=AsyncMock) as mock_sync, \
             patch("app.services.email.send_email_async", mock_send_email):

            res = await approve_order_quote(order_id="ord-487", current_user=self.staff_user)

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
        mock_sync.assert_awaited_once_with("ord-487", new_status="quote_approved", accepted_lines=[created_line])
        mock_send_email.assert_not_called()

    async def test_staff_mark_approved_retry_is_idempotent(self):
        """Issue #487: Retrying approve_order_quote on an already quote_approved order is a safe no-op."""
        order = SimpleNamespace(
            id="ord-487-retry",
            orderNumber="FW-487-R",
            status="quote_approved",
            userId="cust-1",
            items=[],
        )
        db_mock = MagicMock()
        db_mock.order.find_unique = AsyncMock(return_value=order)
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


if __name__ == "__main__":
    unittest.main()
