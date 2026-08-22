"""
Unit Tests for Server-side Invoice PDF Generation (Wave 2)
==========================================================
Tests render_invoice_html, generate_pdf_bytes_from_html, build_invoice_context_from_quote,
and POST /api/invoices/generate endpoint with DB and storage mocks.
"""

import unittest
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import datetime
from httpx import AsyncClient
from httpx._transports.asgi import ASGITransport

from main import app
from app.api.core.db import db
from app.services.storage_service import storage_service
from app.invoices import (
    render_invoice_html,
    generate_pdf_bytes_from_html,
    build_invoice_context_from_quote,
)


class TestInvoiceGeneration(unittest.IsolatedAsyncioTestCase):

    def test_render_invoice_html(self):
        context = {
            "invoice_number": "INV-TEST1234",
            "date": "2026-08-22",
            "bill_to": {"name": "Acme Corp", "email": "billing@acme.com"},
            "rows": [
                {"description": "Bracket Part", "details": "FDM • PLA", "qty": 2, "unit_price": 500.0, "total": 1000.0}
            ],
            "subtotal": 1000.0,
            "shipping_price": 150.0,
            "tax_amount": 180.0,
            "total_amount": 1330.0,
            "notes": "Test invoice notes",
            "quote_id": "test-quote-uuid",
        }
        html = render_invoice_html(context)
        self.assertIn("INV-TEST1234", html)
        self.assertIn("Acme Corp", html)
        self.assertIn("Bracket Part", html)

    def test_generate_pdf_bytes_from_html(self):
        html = "<html><body><h1>Test Invoice</h1></body></html>"
        pdf_bytes = generate_pdf_bytes_from_html(html)
        self.assertIsInstance(pdf_bytes, bytes)
        self.assertGreater(len(pdf_bytes), 0)
        # Check standard PDF header prefix or non-empty payload
        self.assertTrue(pdf_bytes.startswith(b"%PDF") or len(pdf_bytes) > 50)

    def test_build_invoice_context_from_quote(self):
        fake_quote = {
            "id": "12345678-abcd-1234-5678-123456789abc",
            "createdAt": datetime(2026, 8, 22, 10, 0, 0),
            "calculatedPrice": 2500.0,
            "quantity": 2,
            "shippingPrice": 150.0,
            "taxAmount": 450.0,
            "customer": {"name": "John Doe", "email": "john@example.com"},
            "material": {"name": "PLA-Pro"},
            "process": {"name": "FDM"},
            "color": "Black",
        }
        ctx = build_invoice_context_from_quote(fake_quote, entity_type="quote")
        self.assertEqual(ctx["invoice_number"], "INV-12345678")
        self.assertEqual(ctx["bill_to"]["name"], "John Doe")
        self.assertEqual(ctx["subtotal"], 2500.0)
        self.assertEqual(ctx["total_amount"], 3100.0)

    async def test_post_invoices_generate_success(self):
        fake_quote_id = "quote-uuid-9999-8888-7777"
        fake_quote = {
            "id": fake_quote_id,
            "createdAt": datetime.utcnow(),
            "calculatedPrice": 1200.0,
            "quantity": 1,
            "shippingPrice": 150.0,
            "taxAmount": 216.0,
            "customer": {"name": "Jane Doe", "email": "jane@example.com"},
            "material": {"name": "PETG"},
            "process": {"name": "FDM"},
        }

        mock_quotelineitem = MagicMock()
        mock_quotelineitem.find_unique = AsyncMock(return_value=fake_quote)

        with patch.object(db, "quotelineitem", mock_quotelineitem), \
             patch.object(storage_service, "store_file", return_value=(True, None)) as mock_store_file:

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://testserver") as client:
                response = await client.post(
                    "/api/invoices/generate",
                    json={"quoteId": fake_quote_id}
                )

            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertIn("pdfUrl", data)
            self.assertIn("bytesLength", data)
            self.assertGreater(data["bytesLength"], 0)

            # Assert store_file was called with PDF bytes and invoices/ prefix
            mock_store_file.assert_called_once()
            call_args = mock_store_file.call_args[0]
            self.assertTrue(call_args[0].startswith("invoices/invoice-"))
            self.assertIsInstance(call_args[1], bytes)
            self.assertEqual(call_args[2], "application/pdf")

    async def test_post_invoices_generate_404_not_found(self):
        mock_quotelineitem = MagicMock()
        mock_quotelineitem.find_unique = AsyncMock(return_value=None)
        mock_order = MagicMock()
        mock_order.find_unique = AsyncMock(return_value=None)
        mock_project = MagicMock()
        mock_project.find_unique = AsyncMock(return_value=None)

        with patch.object(db, "quotelineitem", mock_quotelineitem), \
             patch.object(db, "order", mock_order), \
             patch.object(db, "project", mock_project):

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://testserver") as client:
                response = await client.post(
                    "/api/invoices/generate",
                    json={"quoteId": "non-existent-uuid"}
                )

            self.assertEqual(response.status_code, 404)
            self.assertIn("Quote or Order not found", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
