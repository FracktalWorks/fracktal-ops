"""
POST /api/customers/orders/{order_id}/send-to-production — unit tests
========================================================================
The portal is the handoff (2026-10-24): the order moves to In Production
and the handoff is logged, with or without email. The email is an extra
copy, sent only when production_handoff_email is set, and its failure never
undoes the handoff. Before, the button refused without a recipient (FW-1A16767E387,
paid, blocked) and "succeeded" without SMTP while nothing reached the factory.

The email content checks below are the 2026-09-08 regression coverage:
payment status and invoice attachment.

Direct function-call style (bypasses FastAPI's Depends() plumbing,
current_user passed as a plain dict) -- same pattern already used for
other role-gated routes in test_routes_integration.py.
"""

import contextlib
import datetime
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api.routes.customer import SendToProduction, send_order_to_production

STAFF = {"id": "u1", "role": "internal", "name": "Staff", "email": "staff@fracktal.in"}


def make_order_item(file_name="bracket.stl", material="PLA", color="White", process="FDM",
                     infill="20%", precision="Normal", qty=1, quote_line_id=None):
    item = MagicMock()
    item.fileName = file_name
    item.materialName = material
    item.color = color
    item.processName = process
    item.infillLabel = infill
    item.precisionLabel = precision
    item.quantity = qty
    item.quoteLineId = quote_line_id
    return item


def make_order(order_number="FW-TEST1", status="paid", payment_method="card", items=None):
    order = MagicMock()
    order.id = "order-1"
    order.orderNumber = order_number
    order.status = status
    order.paymentMethod = payment_method
    order.reviewBeforePayment = False
    order.deliveryMethod = "pickup"
    order.estimatedDays = 3
    order.customer = MagicMock(name="Jane", email="jane@example.com")
    order.items = items if items is not None else [make_order_item()]
    order.sentToProductionAt = None
    order.paidAt = None
    return order


class Handoff:
    """The route with its database and email mocked; .send() calls it."""

    def __init__(self, order, recipient="ops@fracktal.in", email_result=True, already_sent_meanwhile=False):
        self.db = MagicMock()
        self.db.order.find_unique = AsyncMock(return_value=order)
        self.tx = MagicMock()
        self.tx.order.update_many = AsyncMock(return_value=0 if already_sent_meanwhile else 1)
        self.tx.activitylog.create = AsyncMock()
        self.db.tx.return_value.__aenter__ = AsyncMock(return_value=self.tx)
        self.db.tx.return_value.__aexit__ = AsyncMock(return_value=False)
        self.recipient = recipient
        if isinstance(email_result, Exception):
            self.email = AsyncMock(side_effect=email_result)
        else:
            self.email = AsyncMock(return_value=email_result)
        self.invoice = MagicMock(return_value=b"%PDF-fake")

    async def send(self, override_reason=None):
        body = SendToProduction(overrideReason=override_reason) if override_reason is not None else None
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch("app.api.routes.customer.db", self.db))
            stack.enter_context(patch("app.api.routes.app_settings.get_app_setting",
                                      new=AsyncMock(return_value=self.recipient)))
            stack.enter_context(patch("app.services.invoice.generate_invoice_pdf", self.invoice))
            stack.enter_context(patch("app.services.email.send_email_async", self.email))
            return await send_order_to_production(order_id="order-1", body=body, current_user=STAFF)

    @property
    def logged(self):
        return self.tx.activitylog.create.await_args.kwargs["data"]["details"].data

    @property
    def update(self):
        return self.tx.order.update_many.await_args.kwargs

    @property
    def email_body(self):
        return self.email.await_args.kwargs["body"]


class TheHandoffEmailLinks(unittest.IsolatedAsyncioTestCase):
    """Production opens the parts from the email: the links must work there."""

    async def test_each_part_link_is_signed_for_two_weeks_and_named(self):
        import re
        import time
        from urllib.parse import parse_qs, urlparse

        from app.services import file_links

        h = Handoff(make_order(status="paid", items=[make_order_item(file_name="bracket v2.stl", quote_line_id="q1")]))
        h.db.quotelineitem.find_unique = AsyncMock(return_value=MagicMock(
            folderPath="https://backend.example/api/files/quote/abc123.stl", uploadedFileId=None,
        ))
        await h.send()

        link = re.search(r"file: (\S+)", h.email_body).group(1)
        query = parse_qs(urlparse(link).query)
        self.assertEqual(query["name"], ["bracket v2.stl"])
        thirteen_days = time.time() + 13 * 24 * 3600
        self.assertTrue(file_links.verify("quote/abc123.stl", query["exp"][0], query["sig"][0], now=thirteen_days))
        self.assertFalse(file_links.verify("quote/abc123.stl", query["exp"][0], query["sig"][0],
                                           now=time.time() + 15 * 24 * 3600))


class TheHandoff(unittest.IsolatedAsyncioTestCase):
    async def test_a_paid_order_goes_to_production_without_any_email_setup(self):
        h = Handoff(make_order(status="paid"), recipient="")
        result = await h.send()
        self.assertEqual(h.update["data"]["status"], "in_production")
        self.assertIsNotNone(h.update["data"]["sentToProductionAt"])
        self.assertFalse(result["emailed"])
        h.email.assert_not_called()

    async def test_the_handoff_is_logged_with_who_sent_it(self):
        h = Handoff(make_order(status="paid"), recipient="")
        await h.send()
        log = h.tx.activitylog.create.await_args.kwargs["data"]
        self.assertEqual(log["action"], "sent_to_production")
        self.assertEqual(log["userId"], "u1")
        self.assertEqual(log["details"].data["by"], "Staff")

    async def test_an_email_failure_does_not_undo_the_handoff(self):
        h = Handoff(make_order(status="paid"), email_result=RuntimeError("smtp down"))
        result = await h.send()
        self.assertFalse(result["emailed"])
        self.assertEqual(h.update["data"]["status"], "in_production")

    async def test_no_smtp_is_reported_as_not_emailed(self):
        h = Handoff(make_order(status="paid"), email_result=False)
        self.assertFalse((await h.send())["emailed"])

    async def test_a_second_send_is_refused(self):
        order = make_order(status="in_production")
        order.sentToProductionAt = datetime.datetime(2026, 10, 24, 10, 8)
        h = Handoff(order)
        with self.assertRaises(HTTPException) as ctx:
            await h.send()
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("already sent to production on 24 Oct 2026", ctx.exception.detail)
        h.tx.order.update_many.assert_not_called()

    async def test_two_clicks_at_once_send_it_once(self):
        h = Handoff(make_order(status="paid"), already_sent_meanwhile=True)
        with self.assertRaises(HTTPException) as ctx:
            await h.send()
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertEqual(h.update["where"], {"id": "order-1", "sentToProductionAt": None})
        h.tx.activitylog.create.assert_not_called()
        h.email.assert_not_called()

    async def test_cancelled_refunded_or_later_orders_are_refused(self):
        for status in ("cancelled", "refunded", "in_production", "shipped", "delivered"):
            h = Handoff(make_order(status=status, payment_method="pay_later"))
            with self.assertRaises(HTTPException) as ctx:
                await h.send()
            self.assertEqual(ctx.exception.status_code, 409, status)
            h.tx.order.update_many.assert_not_called()

    async def test_unpaid_gateway_order_is_hard_blocked(self):
        """Card/UPI orders must be genuinely 'paid' (set only by the payment
        webhook) before production can be handed the job -- no override."""
        h = Handoff(make_order(status="pending_payment", payment_method="card"))
        with self.assertRaises(HTTPException) as ctx:
            await h.send()
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("paid", ctx.exception.detail)
        h.tx.order.update_many.assert_not_called()

    async def test_a_paid_review_order_moved_on_from_paid_can_still_be_sent(self):
        # Paid, then moved to Confirmed from the status menu: paidAt is the
        # proof, not the status (2026-10-26, #449 H2).
        order = make_order(status="confirmed", payment_method="pay_later")
        order.reviewBeforePayment = True
        order.paidAt = datetime.datetime(2026, 10, 20, 9, 30)
        h = Handoff(order, recipient="")
        await h.send()
        self.assertEqual(h.update["data"]["status"], "in_production")

    async def test_an_unpaid_review_order_is_still_blocked(self):
        order = make_order(status="confirmed", payment_method="pay_later")
        order.reviewBeforePayment = True
        h = Handoff(order)
        with self.assertRaises(HTTPException) as ctx:
            await h.send()
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("submitted for review", ctx.exception.detail)

    async def test_an_unpaid_manual_order_is_blocked_without_a_reason(self):
        # #479, owner decision 2026-12-12: until then these went through unpaid.
        for method in ("bank_transfer", "pay_later"):
            for reason in (None, "", "   "):
                h = Handoff(make_order(status="placed", payment_method=method))
                with self.assertRaises(HTTPException) as ctx:
                    await h.send(override_reason=reason)
                self.assertEqual(ctx.exception.status_code, 400)
                self.assertIn("no payment is recorded", ctx.exception.detail)
                h.tx.order.update_many.assert_not_called()

    async def test_a_too_short_reason_is_refused(self):
        h = Handoff(make_order(status="placed", payment_method="pay_later"))
        with self.assertRaises(HTTPException) as ctx:
            await h.send(override_reason="ok fine")
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("at least 10 characters", ctx.exception.detail)
        h.tx.order.update_many.assert_not_called()

    async def test_staff_send_an_unpaid_manual_order_with_a_reason_which_is_logged(self):
        h = Handoff(make_order(status="placed", payment_method="pay_later"))
        await h.send(override_reason="  Acme Ltd, net-30 terms agreed by Pavan  ")
        self.assertEqual(h.update["data"]["status"], "in_production")
        self.assertEqual(h.logged["unpaidOverrideReason"], "Acme Ltd, net-30 terms agreed by Pavan")
        self.assertEqual(h.logged["by"], "Staff")

    async def test_an_unpaid_manual_order_sent_from_pending_payment_moves_to_in_production(self):
        # Left at pending_payment, the status menu could only cancel it.
        h = Handoff(make_order(status="pending_payment", payment_method="bank_transfer"))
        await h.send(override_reason="Customer's UTR shown on call, bank credit pending")
        self.assertEqual(h.update["data"]["status"], "in_production")

    async def test_no_override_for_card_upi_or_review_orders(self):
        """The reason only unlocks bank transfer / Pay Later that skipped
        review; the 2026-09-09 hard gates stay hard."""
        review = make_order(status="placed", payment_method="pay_later")
        review.reviewBeforePayment = True
        for order in (make_order(status="pending_payment", payment_method="card"),
                      make_order(status="pending_payment", payment_method="upi"), review):
            h = Handoff(order)
            with self.assertRaises(HTTPException) as ctx:
                await h.send(override_reason="Trusted customer, net-30 agreed")
            self.assertEqual(ctx.exception.status_code, 400)
            h.tx.order.update_many.assert_not_called()

    async def test_a_paid_manual_order_needs_no_reason(self):
        order = make_order(status="paid", payment_method="bank_transfer")
        order.paidAt = datetime.datetime(2026, 12, 10, 9, 30)
        h = Handoff(order, recipient="")
        await h.send()
        self.assertEqual(h.update["data"]["status"], "in_production")
        self.assertNotIn("unpaidOverrideReason", h.logged)

    async def test_missing_order_raises_404(self):
        h = Handoff(None)
        with self.assertRaises(HTTPException) as ctx:
            await h.send()
        self.assertEqual(ctx.exception.status_code, 404)


class TheEmailCopy(unittest.IsolatedAsyncioTestCase):
    async def test_paid_order_includes_payment_status_and_invoice_attachment(self):
        h = Handoff(make_order(status="paid"))
        self.assertTrue((await h.send())["emailed"])
        h.invoice.assert_called_once()
        kw = h.email.await_args.kwargs
        self.assertEqual(kw["to"], "ops@fracktal.in")
        self.assertEqual(kw["attachments"][0][0], "order-summary-FW-TEST1.pdf")
        self.assertIn("Payment status: PAID", kw["body"])
        self.assertEqual(kw["reply_to"], "staff@fracktal.in")

    async def test_paid_then_moved_on_says_paid_with_the_date(self):
        # The email used to print the status: CONFIRMED, and "confirm payment
        # separately" for a bank transfer staff had already recorded (#449 H2).
        order = make_order(status="confirmed", payment_method="bank_transfer")
        order.paidAt = datetime.datetime(2026, 10, 20, 9, 30)
        h = Handoff(order)
        await h.send()
        self.assertIn("Payment status: PAID on 20 Oct 2026", h.email_body)
        self.assertNotIn("confirm payment separately", h.email_body)

    async def test_unpaid_bank_transfer_says_not_paid_and_why_it_was_sent(self):
        h = Handoff(make_order(status="placed", payment_method="bank_transfer"))
        await h.send(override_reason="Acme Ltd, net-30 terms agreed by Pavan")
        self.assertIn(
            "Payment status: NOT PAID (bank transfer). Sent before payment by Staff: "
            "Acme Ltd, net-30 terms agreed by Pavan",
            h.email_body,
        )

    async def test_email_links_the_priced_file_not_a_legacy_row_with_the_same_hash(self):
        """The file URL in the production email comes from the quote's own
        folderPath. find_first(geometryHash) can return a dead legacy <uuid>.stl
        row that shares the hash after the storage cutover."""
        good_url = "https://api.example.com/api/files/quote/" + "ab" * 32 + ".stl"
        h = Handoff(make_order(status="paid", items=[make_order_item(quote_line_id="q1")]))
        h.db.quotelineitem.find_unique = AsyncMock(return_value=MagicMock(folderPath=good_url, geometryHash="ab" * 32))
        h.db.uploadedfile.find_first = AsyncMock(return_value=MagicMock(fileUrl="https://api.example.com/api/files/8a5c-legacy.stl"))
        await h.send()
        self.assertIn(good_url, h.email_body)
        self.assertNotIn("8a5c-legacy.stl", h.email_body)

    async def test_a_delivery_order_gives_the_factory_the_address(self):
        # Orders store standard/express/pickup; the line checked for "courier".
        order = make_order(status="paid")
        order.deliveryMethod = "standard"
        order.billingName, order.contactEmail = "Pavan", "p@example.com"
        order.deliveryLine1, order.deliveryCity, order.deliveryPincode = "Peenya Phase 3", "Bengaluru", "560057"
        for field in ("billingCompany", "contactPhone", "deliveryLine2", "deliveryState", "deliveryCountry"):
            setattr(order, field, None)
        h = Handoff(order)
        await h.send()
        self.assertIn("Delivery Address: Peenya Phase 3", h.email_body)

    async def test_unpaid_pay_later_flags_it_explicitly_in_the_body(self):
        h = Handoff(make_order(status="pending_payment", payment_method="pay_later"))
        await h.send(override_reason="Repeat customer, invoice on delivery agreed")
        self.assertIn("Payment status: NOT PAID (pay later)", h.email_body)
        self.assertIn("Repeat customer, invoice on delivery agreed", h.email_body)

    async def test_invoice_generation_failure_does_not_block_the_email(self):
        """Best-effort, same spirit as the order-confirmation email's own
        invoice generation -- a PDF failure must never block the handoff."""
        h = Handoff(make_order(status="paid"))
        h.invoice.side_effect = RuntimeError("boom")
        self.assertTrue((await h.send())["emailed"])
        self.assertIsNone(h.email.await_args.kwargs["attachments"])


if __name__ == "__main__":
    unittest.main()
