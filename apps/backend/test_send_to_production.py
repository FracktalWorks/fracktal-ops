"""
POST /api/customers/orders/{order_id}/send-to-production — unit tests
========================================================================
Regression coverage for the 2026-09-08 fix: this email previously carried
neither a payment status nor an invoice attachment, despite the app
already having working invoice-PDF generation (used by the order-
confirmation email) sitting unused here. No prior test coverage existed
for this route at all.

Direct function-call style (bypasses FastAPI's Depends() plumbing,
current_user passed as a plain dict) -- same pattern already used for
other role-gated routes in test_routes_integration.py.
"""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException

from app.api.routes.customer import send_order_to_production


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
    order.deliveryMethod = "pickup"
    order.estimatedDays = 3
    order.customer = MagicMock(name="Jane", email="jane@example.com")
    order.items = items if items is not None else [make_order_item()]
    order.sentToProductionAt = None
    return order


class TestSendToProduction(unittest.IsolatedAsyncioTestCase):
    async def test_paid_order_includes_payment_status_and_invoice_attachment(self):
        order = make_order(status="paid")

        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.app_settings.get_app_setting", new=AsyncMock(return_value="ops@fracktal.in")), \
             patch("app.services.invoice.generate_invoice_pdf", return_value=b"%PDF-fake") as mock_invoice, \
             patch("app.services.email.send_email_async", new=AsyncMock(return_value=True)) as mock_send:
            mock_db.order.find_unique = AsyncMock(return_value=order)
            mock_db.order.update = AsyncMock(return_value=order)

            result = await send_order_to_production(
                order_id="order-1",
                current_user={"id": "u1", "role": "internal", "name": "Staff"},
            )

        self.assertTrue(result["sentViaSmtp"])
        mock_invoice.assert_called_once()

        _, call_kwargs = mock_send.call_args
        self.assertIsNotNone(call_kwargs["attachments"])
        self.assertEqual(call_kwargs["attachments"][0][0], "invoice-FW-TEST1.pdf")
        self.assertIn("Payment status: PAID", call_kwargs["body"])

    async def test_email_links_the_priced_file_not_a_legacy_row_with_the_same_hash(self):
        """The file URL in the production email comes from the quote's own
        folderPath. find_first(geometryHash) can return a dead legacy <uuid>.stl
        row that shares the hash after the storage cutover."""
        good_url = "https://api.example.com/api/files/quote/" + "ab" * 32 + ".stl"
        legacy = MagicMock(fileUrl="https://api.example.com/api/files/8a5c-legacy.stl")
        quote = MagicMock(folderPath=good_url, geometryHash="ab" * 32)
        order = make_order(status="paid", items=[make_order_item(quote_line_id="q1")])

        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.app_settings.get_app_setting", new=AsyncMock(return_value="ops@fracktal.in")), \
             patch("app.services.invoice.generate_invoice_pdf", return_value=b"%PDF-fake"), \
             patch("app.services.email.send_email_async", new=AsyncMock(return_value=True)) as mock_send:
            mock_db.order.find_unique = AsyncMock(return_value=order)
            mock_db.order.update = AsyncMock(return_value=order)
            mock_db.quotelineitem.find_unique = AsyncMock(return_value=quote)
            mock_db.uploadedfile.find_first = AsyncMock(return_value=legacy)

            await send_order_to_production(
                order_id="order-1",
                current_user={"id": "u1", "role": "internal", "name": "Staff"},
            )

        body = mock_send.call_args.kwargs["body"]
        self.assertIn(good_url, body)
        self.assertNotIn("8a5c-legacy.stl", body)

    async def test_unpaid_gateway_order_is_hard_blocked(self):
        """Card/UPI orders must be genuinely 'paid' (set only by the payment
        webhook) before production can be handed the job -- no override."""
        order = make_order(status="pending_payment", payment_method="card")

        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=order)

            with self.assertRaises(HTTPException) as ctx:
                await send_order_to_production(
                    order_id="order-1",
                    current_user={"id": "u1", "role": "internal", "name": "Staff"},
                )
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertIn("paid", ctx.exception.detail)

    async def test_paid_gateway_order_is_allowed(self):
        order = make_order(status="paid", payment_method="card")

        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.app_settings.get_app_setting", new=AsyncMock(return_value="ops@fracktal.in")), \
             patch("app.services.invoice.generate_invoice_pdf", return_value=b"%PDF-fake"), \
             patch("app.services.email.send_email_async", new=AsyncMock(return_value=True)):
            mock_db.order.find_unique = AsyncMock(return_value=order)
            mock_db.order.update = AsyncMock(return_value=order)

            result = await send_order_to_production(
                order_id="order-1",
                current_user={"id": "u1", "role": "internal", "name": "Staff"},
            )
        self.assertTrue(result["sentViaSmtp"])

    async def test_unpaid_manual_method_flags_it_explicitly_in_the_body(self):
        order = make_order(status="pending_payment", payment_method="bank_transfer")

        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.app_settings.get_app_setting", new=AsyncMock(return_value="ops@fracktal.in")), \
             patch("app.services.invoice.generate_invoice_pdf", return_value=b"%PDF-fake"), \
             patch("app.services.email.send_email_async", new=AsyncMock(return_value=True)) as mock_send:
            mock_db.order.find_unique = AsyncMock(return_value=order)
            mock_db.order.update = AsyncMock(return_value=order)

            await send_order_to_production(
                order_id="order-1",
                current_user={"id": "u1", "role": "internal", "name": "Staff"},
            )

        _, call_kwargs = mock_send.call_args
        self.assertIn("PENDING_PAYMENT", call_kwargs["body"])
        self.assertIn("manual bank transfer", call_kwargs["body"])

    async def test_invoice_generation_failure_does_not_block_the_email(self):
        """Best-effort, same spirit as the order-confirmation email's own
        invoice generation -- a PDF failure must never block the actual
        production handoff."""
        order = make_order(status="paid")

        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.app_settings.get_app_setting", new=AsyncMock(return_value="ops@fracktal.in")), \
             patch("app.services.invoice.generate_invoice_pdf", side_effect=RuntimeError("boom")), \
             patch("app.services.email.send_email_async", new=AsyncMock(return_value=True)) as mock_send:
            mock_db.order.find_unique = AsyncMock(return_value=order)
            mock_db.order.update = AsyncMock(return_value=order)

            result = await send_order_to_production(
                order_id="order-1",
                current_user={"id": "u1", "role": "internal", "name": "Staff"},
            )

        self.assertTrue(result["sentViaSmtp"])
        _, call_kwargs = mock_send.call_args
        self.assertIsNone(call_kwargs["attachments"])

    async def test_no_recipient_configured_raises_400(self):
        order = make_order()

        with patch("app.api.routes.customer.db") as mock_db, \
             patch("app.api.routes.app_settings.get_app_setting", new=AsyncMock(return_value="")):
            mock_db.order.find_unique = AsyncMock(return_value=order)

            with self.assertRaises(HTTPException) as ctx:
                await send_order_to_production(
                    order_id="order-1",
                    current_user={"id": "u1", "role": "internal", "name": "Staff"},
                )
            self.assertEqual(ctx.exception.status_code, 400)

    async def test_missing_order_raises_404(self):
        with patch("app.api.routes.customer.db") as mock_db:
            mock_db.order.find_unique = AsyncMock(return_value=None)

            with self.assertRaises(HTTPException) as ctx:
                await send_order_to_production(
                    order_id="does-not-exist",
                    current_user={"id": "u1", "role": "internal", "name": "Staff"},
                )
            self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
